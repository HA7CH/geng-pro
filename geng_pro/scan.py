"""Scan engine: orchestrates ingest -> classify -> grid -> detectors -> score.

Produces a single, self-describing JSON report per file. Designed to be
idempotent and per-file resumable (the unit the Ralph Loop processes).
"""
from __future__ import annotations

import math
import os

import numpy as np

from . import __version__
from . import detectors_core as dc
from .classify import classify_column, detect_grid, fits_round_grid
from .ingest import load_table
from .scoring import aggregate


def _finding_to_dict(f):
    return {
        "test_id": f.test_id, "name": f.name, "column": f.column,
        "applicable": f.applicable, "reason": f.reason,
        "sub_score": round(f.sub_score, 4), "group": f.group,
        "metric": _jsonify(f.metric), "p_value": f.p_value,
        "explanation": f.explanation, "cells": f.cells, "fp_note": f.fp_note,
    }


def _jsonify(o):
    if isinstance(o, dict):
        return {k: _jsonify(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonify(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    return o


def scan_sheet(sheet, tier="core"):
    cols = sheet.columns
    classes = {}
    grids = {}
    col_meta = []
    for c in cols:
        klass, reasons = classify_column(c)
        classes[c.name] = klass
        grid = detect_grid(c.values, c.decimals)
        grid["round_grid"] = fits_round_grid(c.values)
        grids[c.name] = grid
        col_meta.append({
            "name": c.name, "classified_as": klass, "reasons": reasons,
            "n": c.n, "precision_source": c.precision_source,
            "modal_decimals": grid.get("maxdec"),
            "on_round_grid": grid.get("round_grid"),
            "last_digit_support": grid.get("last_digit_support"),
        })

    findings = []
    for c in cols:
        k = classes[c.name]
        g = grids[c.name]
        findings.append(dc.t01_mixed_precision(c))
        findings.append(dc.t02_last_digit(c, k, g))
        findings.append(dc.t03_identical_tail(c, k, g))
        r5 = dc.t05_progression(c, k, g)
        findings.extend(r5 if isinstance(r5, list) else [r5])
        findings.append(dc.t07_degenerate(c, k, g))
    # table-level
    findings.extend(dc.t04_fixed_relation(cols, classes))
    findings.append(dc.t06_duplicates(cols, classes))

    # data quality
    any_recoverable = any(c.precision_source in ("raw-string", "number-format") for c in cols)
    dq = {
        "precision_recoverable": any_recoverable,
        "parse_confidence": 1.0,  # direct xlsx/csv parse; PDF path would lower this
        "n_columns": len(cols),
        "n_rows": sheet.n_rows,
    }
    overall = aggregate(findings, dq)

    return {
        "sheet": sheet.name,
        "columns": col_meta,
        "tests": [_finding_to_dict(f) for f in findings],
        "overall": overall,
    }


def scan_file(path, tier="core", sheet_name=None):
    table = load_table(path)
    sheets_out = []
    worst_order = ["GREEN", "YELLOW", "ORANGE", "RED"]
    worst = "GREEN"
    for sh in table.sheets:
        if sheet_name and sh.name != sheet_name:
            continue
        if not sh.columns:
            continue
        res = scan_sheet(sh, tier=tier)
        sheets_out.append(res)
        b = res["overall"]["band"]
        if worst_order.index(b) > worst_order.index(worst):
            worst = b
    file_score = max((s["overall"]["score_0_100"] for s in sheets_out), default=0)
    return {
        "schema_version": 1,
        "tool": "geng-pro",
        "version": __version__,
        "file": os.path.abspath(path),
        "file_name": os.path.basename(path),
        "tier": tier,
        "sheets": sheets_out,
        "file_band": worst,
        "file_score_0_100": file_score,
        "disclaimer": "筛查预警，非定论。仅对论文数据本身，不针对任何个人。",
    }


def scan_paper(paths, tier="core", paper_meta=None):
    """Aggregate multiple supplementary files into ONE paper-level suspicion score.

    This is the skill's headline output: every paper -> a single score + band.
    paper_score = max file score (the most anomalous file drives it);
    paper_band = worst file band; plus breadth (how many files/tests fired).
    No benign-explanation discounting -- this is the RAW statistical suspicion.
    """
    import os as _os
    order = ["GREEN", "YELLOW", "ORANGE", "RED"]
    files = []
    worst = 0
    total_fired = 0
    flagged = 0
    red_files = 0
    anomaly_types = set()
    for p in paths:
        try:
            r = scan_file(p, tier=tier)
        except Exception as e:
            files.append({"file": _os.path.basename(p), "band": "ERROR",
                          "score_0_100": 0, "error": str(e), "fired": []})
            continue
        fired = sorted({t["test_id"] for sh in r["sheets"] for t in sh["tests"]
                        if t["applicable"] and t["sub_score"] > 0})
        nf = sum(1 for sh in r["sheets"] for t in sh["tests"]
                 if t["applicable"] and t["sub_score"] > 0)
        b = r["file_band"]
        worst = max(worst, order.index(b))
        total_fired += nf
        if b in ("ORANGE", "RED"):
            flagged += 1
        if b == "RED":
            red_files += 1
        anomaly_types |= set(fired)
        files.append({"file": r["file_name"], "band": b,
                      "score_0_100": r["file_score_0_100"], "fired": fired,
                      "n_fired": nf, "report": r})
    paper_score = max((f["score_0_100"] for f in files), default=0)
    paper_band = order[worst]
    return {
        "schema_version": 1, "tool": "geng-pro", "version": __version__,
        "kind": "paper", "meta": paper_meta or {},
        "n_files": len(files), "flagged_files": flagged, "red_files": red_files,
        "total_fired": total_fired, "anomaly_types": sorted(anomaly_types),
        "paper_band": paper_band, "paper_score_0_100": paper_score,
        "files": files,
        "disclaimer": "筛查预警，非定论。仅对论文数据本身，不针对任何个人。",
    }
