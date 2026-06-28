"""Ingest xlsx / xlsm / csv / tsv into a column model that PRESERVES the
displayed decimal precision -- load-bearing for the digit/precision tests.

The single hardest thing here: if a value was ever round-tripped through a
float, trailing zeros are lost and precision is UNRECOVERABLE. We track a
`precision_source` per column so downstream tests can refuse to guess.
"""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

_NUM_RE = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?([eE][+-]?\d+)?%?$")


def _parse_number(s):
    """Return (float_value_or_None, decimals_or_None, is_sci)."""
    if s is None:
        return None, None, False
    t = str(s).strip()
    if t == "" or not _NUM_RE.match(t) or t in {"+", "-", "."}:
        return None, None, False
    pct = t.endswith("%")
    core = t[:-1] if pct else t
    core = core.replace(",", "")
    try:
        val = float(core)
    except ValueError:
        return None, None, False
    if pct:
        val = val / 100.0
    is_sci = "e" in core.lower()
    if is_sci:
        return val, None, True
    if "." in core:
        dec = len(core.split(".", 1)[1])
    else:
        dec = 0
    # percent shifts the decimal point by 2 when expressed as a fraction
    if pct and dec is not None:
        dec = dec + 2
    return val, dec, False


def _decimals_from_number_format(fmt):
    """Infer fixed decimal count from an openpyxl number_format like '0.00'."""
    if not fmt or fmt in ("General", "@"):
        return None
    # take the part before ';' (positive format), strip color/text tokens
    f = fmt.split(";")[0]
    f = re.sub(r"\[[^\]]*\]", "", f)
    f = f.replace('"', "")
    m = re.search(r"\.([0#]+)", f)
    if not m:
        if re.search(r"[0#]", f):
            return 0
        return None
    return len(m.group(1))


@dataclass
class Column:
    name: str
    index: int
    coords: List[str] = field(default_factory=list)
    raw: List[Optional[str]] = field(default_factory=list)
    values: Optional[np.ndarray] = None
    decimals: List[Optional[int]] = field(default_factory=list)
    precision_source: str = "unknown"  # raw-string|number-format|float-repr|unknown

    @property
    def numeric_values(self):
        v = self.values
        return v[~np.isnan(v)] if v is not None else np.array([])

    @property
    def n(self):
        return int(np.count_nonzero(~np.isnan(self.values))) if self.values is not None else 0


@dataclass
class Sheet:
    name: str
    columns: List[Column]
    n_rows: int


@dataclass
class Table:
    path: str
    sheets: List[Sheet]


def _is_headerish(row):
    vals = [c for c in row if c not in (None, "")]
    if not vals:
        return False
    numeric = sum(1 for c in vals if _parse_number(c)[0] is not None)
    return numeric <= len(vals) * 0.34  # mostly non-numeric => header


def _build_columns(header, rows, coord_rows, src):
    ncol = max((len(r) for r in rows), default=0)
    if header:
        names = [str(header[i]) if i < len(header) and header[i] not in (None, "") else f"col{i+1}" for i in range(ncol)]
    else:
        names = [f"col{i+1}" for i in range(ncol)]
    cols = []
    for i in range(ncol):
        c = Column(name=names[i], index=i, precision_source=src)
        for r_i, row in enumerate(rows):
            cell = row[i] if i < len(row) else None
            coord = coord_rows[r_i][i] if coord_rows and i < len(coord_rows[r_i]) else f"R{r_i+1}C{i+1}"
            val, dec, _ = _parse_number(cell)
            c.raw.append(None if cell is None else str(cell))
            c.decimals.append(dec)
            c.coords.append(coord)
        c.values = np.array([_parse_number(x)[0] if x is not None else np.nan for x in c.raw], dtype=float)
        cols.append(c)
    return cols


def _read_csv(path):
    delim = "\t" if path.lower().endswith((".tsv",)) else ","
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = list(csv.reader(f, delimiter=delim))
    if not reader:
        return Table(path, [])
    header = reader[0] if _is_headerish(reader[0]) else None
    body = reader[1:] if header else reader
    coords = [[f"R{r+1}C{i+1}" for i in range(len(row))] for r, row in enumerate(body)]
    cols = _build_columns(header, body, coords, src="raw-string")
    return Table(path, [Sheet(os.path.basename(path), cols, len(body))])


def _read_xlsx(path):
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True, read_only=False)
    sheets = []
    for ws in wb.worksheets:
        grid = list(ws.iter_rows())
        if not grid:
            sheets.append(Sheet(ws.title, [], 0))
            continue
        # build display strings + per-cell decimals from number_format
        disp_rows, coord_rows, fmt_cols = [], [], {}
        for r in grid:
            disp, crd = [], []
            for ci, cell in enumerate(r):
                v = cell.value
                fmt = cell.number_format
                disp.append(None if v is None else (str(v)))
                crd.append(cell.coordinate)
                fmt_cols.setdefault(ci, []).append(_decimals_from_number_format(fmt))
            disp_rows.append(disp)
            coord_rows.append(crd)
        header = disp_rows[0] if _is_headerish([c for c in disp_rows[0]]) else None
        body = disp_rows[1:] if header else disp_rows
        body_coords = coord_rows[1:] if header else coord_rows
        cols = _build_columns(header, body, body_coords, src="float-repr")
        # overlay number-format decimals where available & consistent (recovers trailing zeros)
        fmt_offset = 1 if header else 0
        for c in cols:
            fmts = [d for d in fmt_cols.get(c.index, [])[fmt_offset:] if d is not None]
            if fmts and len(set(fmts)) == 1:
                fixed = fmts[0]
                c.precision_source = "number-format"
                c.decimals = [fixed if (c.values is not None and not np.isnan(c.values[i])) else None
                              for i in range(len(c.decimals))]
        sheets.append(Sheet(ws.title, cols, len(body)))
    return Table(path, sheets)


def load_table(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    if ext in (".csv", ".tsv", ".txt"):
        return _read_csv(path)
    raise ValueError(f"unsupported file type: {ext}")
