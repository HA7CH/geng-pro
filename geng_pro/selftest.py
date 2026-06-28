"""Synthetic selftest: build a clean table and a fabricated table, scan both,
assert the fabricated one bands higher. ~instant, ships as a calibration anchor.
"""
from __future__ import annotations

import os
import tempfile

import numpy as np

from .scan import scan_file


def _write_xlsx(path, sheets):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for name, headers, rows, fmts in sheets:
        ws = wb.create_sheet(name)
        ws.append(headers)
        for r in rows:
            ws.append(list(r))
        if fmts:
            for ci, fmt in fmts.items():
                for row in range(2, len(rows) + 2):
                    ws.cell(row=row, column=ci + 1).number_format = fmt
    wb.save(path)


def _clean_table(path):
    rng = np.random.default_rng(7)
    n = 120
    w = np.round(rng.normal(22.0, 2.5, n), 2)     # mouse weights, natural noise
    vol = np.round(rng.gamma(3.0, 1.5, n), 2)
    expr = np.round(rng.lognormal(1.0, 0.6, n), 3)
    headers = ["weight_g", "volume_mL", "expression"]
    rows = list(zip(w, vol, expr))
    _write_xlsx(path, [("Source Data", headers, rows, {0: "0.00", 1: "0.00", 2: "0.000"})])


def _fabricated_table(path):
    rng = np.random.default_rng(3)
    n = 120
    # T02: last digit all 5
    col_a = np.array([round(rng.uniform(10, 40)) + 0.05 + 0.1 * round(rng.uniform(0, 9)) for _ in range(n)])
    col_a = np.round(np.floor(col_a) + 0.5, 1)  # everything ends in .5
    # T04: col_b = col_a + 0.3 exactly
    col_b = np.round(col_a + 0.3, 1)
    # T03/T07: many share identical 2-decimal tail .43, several identical
    base = rng.integers(5, 80, n).astype(float)
    col_c = np.round(base + 0.43, 2)
    col_c[:8] = 12.43  # 8 identical
    headers = ["measure_a", "measure_b", "readout_c"]
    rows = list(zip(col_a, col_b, col_c))
    _write_xlsx(path, [("Source Data", headers, rows, {0: "0.0", 1: "0.0", 2: "0.00"})])


def run_selftest():
    d = tempfile.mkdtemp(prefix="gengpro-selftest-")
    clean = os.path.join(d, "clean.xlsx")
    fab = os.path.join(d, "fabricated.xlsx")
    _clean_table(clean)
    _fabricated_table(fab)
    rc = scan_file(clean, tier="core")
    rf = scan_file(fab, tier="core")
    order = ["GREEN", "YELLOW", "ORANGE", "RED"]
    print(f"selftest:")
    print(f"  clean      -> band={rc['file_band']:7} score={rc['file_score_0_100']}")
    print(f"  fabricated -> band={rf['file_band']:7} score={rf['file_score_0_100']}")
    fired = [t['test_id'] for s in rf['sheets'] for t in s['tests'] if t['applicable'] and t['sub_score'] > 0]
    print(f"  fabricated fired: {sorted(set(fired))}")
    ok = (order.index(rf['file_band']) > order.index(rc['file_band'])
          and rc['file_band'] in ("GREEN", "YELLOW")
          and rf['file_band'] in ("ORANGE", "RED"))
    print("  RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1
