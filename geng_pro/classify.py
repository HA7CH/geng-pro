"""Column classification + quantization/grid detection.

This runs BEFORE scoring and is the single biggest defense against false
positives (verify-agent's top systemic note): tests only fire on columns of
the right kind, and digit/duplicate tests are gated on whether a column sits
on a coarse rounding grid.
"""
from __future__ import annotations

import math
import re
from functools import reduce

import numpy as np

ID_RE = re.compile(r"\b(id|code|index|idx|no|number|序号|编号|样本号?|sample(_?id)?|name|名称|barcode|accession)\b", re.I)
DESIGN_RE = re.compile(r"\b(dose|dosage|conc|concentration|dilution|time|day|days|hour|hr|min|minute|week|month|passage|temp|temperature|ph|wavelength|cycle|step|时间|剂量|浓度|稀释|天|小时|温度|波长)\b", re.I)
DERIVED_RE = re.compile(r"\b(total|sum|delta|change|diff|difference|ratio|fold|mean|avg|average|median|std|sd|sem|se|cumulative|cum|normali[sz]ed|norm|converted|percent|pct|rate|proportion|score|_2|_diff|相对|比值|倍数|累计|归一|百分|总和|均值|平均)\b", re.I)
PCT_RE = re.compile(r"(%|percent|pct|rate|proportion|fraction|比例|百分|占比)", re.I)

ROUND_GRIDS = [
    1e-6, 2.5e-6, 5e-6, 1e-5, 2.5e-5, 5e-5,
    1e-4, 2.5e-4, 5e-4, 1e-3, 2e-3, 2.5e-3, 5e-3,
    0.01, 0.02, 0.025, 0.05, 0.1, 0.2, 0.25, 0.5,
    1, 2, 2.5, 5, 10, 20, 25, 50, 100, 250, 500, 1000,
]


def _gcd_int(nums):
    nums = [int(abs(x)) for x in nums if x != 0]
    if not nums:
        return 0
    return reduce(math.gcd, nums)


def detect_grid(values, decimals):
    """Return a dict describing the value lattice / rounding grid of a column.

    keys: maxdec, lattice_step (offset-invariant finest spacing),
          grid_abs (multiples-of grid from zero, the rounding grid),
          last_digit_support (sorted observed last displayed digits),
          coarse (True if last-digit choice is mechanically restricted),
          distinct, n
    """
    v = np.asarray([x for x in values if x is not None and not (isinstance(x, float) and math.isnan(x))], dtype=float)
    v = v[~np.isnan(v)]
    n = v.size
    out = {"maxdec": None, "lattice_step": None, "grid_abs": None,
           "last_digit_support": [], "coarse": False, "distinct": int(np.unique(v).size) if n else 0, "n": int(n)}
    if n < 3:
        return out
    decs = [d for d in (decimals or []) if d is not None]
    maxdec = max(decs) if decs else 0
    maxdec = min(maxdec, 8)
    out["maxdec"] = maxdec
    scale = 10 ** maxdec
    ints = np.rint(v * scale).astype(np.int64)
    uniq = np.unique(ints)
    if uniq.size >= 2:
        diffs = np.diff(uniq)
        g_lat = _gcd_int(diffs.tolist())
        if g_lat > 0:
            out["lattice_step"] = g_lat / scale
        g_abs = _gcd_int(uniq.tolist())
        if g_abs > 0:
            out["grid_abs"] = g_abs / scale
    # observed last displayed digit (at maxdec precision)
    last = (ints % 10).tolist()
    support = sorted(set(last))
    out["last_digit_support"] = support
    # BENIGN measurement grid: a real coarse instrument grid passes through 0
    # and is an even divisor of 10 (e.g. {0,5} step 5, {0,2,4,6,8} step 2,
    # {0} step 10). A support that is a SINGLE non-zero digit ({5}, {3}) or an
    # asymmetric set is NOT a benign grid -- it IS the digit-preference signal,
    # so digit tests must still fire. (verify-agent: don't suppress the signal.)
    benign = False
    if 0 in support and support:
        g = min([x for x in support if x > 0], default=0)
        if g == 0:
            benign = True  # only {0}
        elif 10 % g == 0 and all((x % g) == 0 for x in support):
            benign = True
    out["benign_grid"] = benign
    out["coarse"] = benign  # back-compat: detectors gate on benign grids only
    return out


def fits_round_grid(values):
    """Return the coarsest standard round grid the data lies on, or None.

    Used to flag benign 'rounded to 0.5 / 0.1 / 5' presentation.
    """
    v = np.asarray([x for x in values if x is not None and not (isinstance(x, float) and math.isnan(x))], dtype=float)
    v = v[~np.isnan(v)]
    if v.size < 4 or np.unique(v).size < 3:
        return None
    rng = float(np.max(v) - np.min(v))
    best = None
    for g in ROUND_GRIDS:
        if rng / g < 2:  # grid must be meaningfully finer than the spread
            continue
        rem = np.abs(v / g - np.rint(v / g))
        if np.all(rem < 1e-6):
            best = g  # keep going; ROUND_GRIDS ascending so last passing is coarsest
    return best


def classify_column(col):
    """Return (klass, reasons) for a Column."""
    name = (col.name or "").lower()
    v = col.numeric_values
    n = v.size
    reasons = []
    if n == 0:
        return "non-numeric", ["no parseable numbers"]

    is_all_int = bool(np.all(np.equal(np.mod(v, 1), 0)))
    # id / code
    if ID_RE.search(name):
        reasons.append(f"header matches id/code pattern")
        return "id-or-code", reasons
    if is_all_int and n >= 5:
        s = np.sort(np.unique(v))
        if s.size == n and np.all(np.diff(s) == 1):
            reasons.append("strictly sequential integers (row index)")
            return "id-or-code", reasons
    # derived
    if DERIVED_RE.search(name):
        reasons.append("header implies derived/aggregate quantity")
        return "derived", reasons
    # design axis
    if DESIGN_RE.search(name):
        reasons.append("header implies experimental design axis")
        return "design-axis", reasons
    # bounded / percentage
    if PCT_RE.search(name):
        reasons.append("header implies percentage/rate")
        return "bounded-or-percentage", reasons
    lo, hi = float(np.min(v)), float(np.max(v))
    if lo >= 0.0 and hi <= 1.0:
        reasons.append("all values in [0,1] (proportion-like)")
        return "bounded-or-percentage", reasons
    if lo >= 0.0 and hi <= 100.0 and (np.any((v > 1) & (v < 100))):
        # could be percent; weak signal, keep as continuous unless header said so
        pass
    if is_all_int:
        reasons.append("all integer values (count-like)")
        return "integer-count", reasons
    reasons.append("continuous float measurement (default)")
    return "continuous-measurement", reasons
