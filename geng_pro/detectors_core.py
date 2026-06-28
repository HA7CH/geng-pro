"""Core detection battery (T01-T07) -- the 7 tests that map 1:1 onto the five
confirmed 耿同学 cases. Every test returns a Finding with a real statistic,
the offending cell coordinates, a [0,1] sub_score, and a mandatory
false-positive note. Verify-agent corrections are folded in (see notes).

A test that does not apply returns Finding(applicable=False, reason=...).
Sub-scores are NEVER fabricated certainty; the report layer labels everything
'screening flag, not proof'.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

from . import stats as st
from .classify import detect_grid


@dataclass
class Finding:
    test_id: str
    name: str
    column: str
    applicable: bool = True
    reason: str = ""              # why not applicable, if applicable=False
    sub_score: float = 0.0       # [0,1]
    metric: dict = field(default_factory=dict)
    p_value: Optional[float] = None
    explanation: str = ""        # layperson, 耿同学-style
    cells: List[str] = field(default_factory=list)
    fp_note: str = ""
    group: str = "misc"          # independence group for convergence accounting


def _last_digit_at(value, dec):
    """Last DISPLAYED significant digit."""
    if dec is None:
        return None
    scale = 10 ** dec
    return int(round(value * scale)) % 10


def _frac_tail2(value):
    """Two-digit fractional tail as an int 0..99, from the value's magnitude."""
    f = abs(value) - math.floor(abs(value))
    return int(round(f * 100)) % 100


# --------------------------------------------------------------------------
# T01 Mixed decimal-precision  (王平: 195 mice @2dp, 1 @1dp)
# --------------------------------------------------------------------------
def t01_mixed_precision(col):
    f = Finding("T01", "混合小数位 mixed decimal precision", col.name, group="precision")
    if col.precision_source == "float-repr":
        f.applicable = False
        f.reason = "trailing-zero precision not recoverable (file stored as float); skipping rather than guessing"
        return f
    decs = [d for d, r in zip(col.decimals, col.raw) if d is not None and r is not None]
    if len(decs) < 10:
        f.applicable = False
        f.reason = "fewer than 10 values with recoverable precision"
        return f
    cnt = Counter(decs)
    modal_dec, modal_n = cnt.most_common(1)[0]
    n = len(decs)
    modal_frac = modal_n / n
    minority = n - modal_n
    minority_frac = minority / n
    f.metric = {"modal_precision": modal_dec, "n": n, "n_outliers": minority,
                "outlier_fraction": round(minority_frac, 4), "precision_hist": dict(cnt)}
    # verify-agent T01: a LONE odd cell is the most likely BENIGN typo; require
    # the minority to be small but NONZERO, and cap a single-cell case to 'minor'.
    if modal_frac >= 0.9 and 0 < minority < 0.1 * n:
        odd = [c for c, d in zip(col.coords, col.decimals) if d is not None and d != modal_dec]
        f.cells = odd[:50]
        if minority == 1:
            f.sub_score = 0.25  # capped: lone outlier == most consistent with a formatting/typo artifact
        else:
            f.sub_score = min(0.7, 0.3 + 0.4 * (minority / (0.1 * n)))
        f.explanation = (f"列「{col.name}」{modal_n}/{n} 个值精确到 {modal_dec} 位小数，"
                         f"但有 {minority} 个值是其它精度。真实仪器读数小数位通常恒定。")
        f.fp_note = ("单个异常精度最可能是录入/格式化笔误，而非伪造；少量整数混入小数、或两台仪器/两种单位也属正常。"
                     "仅当与同列其它检测共同出现时才值得关注。")
    else:
        f.explanation = f"精度分布无明显单点异常（众数精度 {modal_dec} 位，占 {modal_frac:.0%}）。"
    return f


# --------------------------------------------------------------------------
# T02 Last-digit uniformity  (王平: whole column ends in 5)
# --------------------------------------------------------------------------
def t02_last_digit(col, klass, grid):
    f = Finding("T02", "末位数字集中 last-digit concentration", col.name, group="digit")
    if klass not in ("continuous-measurement",):
        f.applicable = False
        f.reason = f"only applies to continuous measurements (column is {klass})"
        return f
    if col.precision_source == "float-repr":
        f.applicable = False
        f.reason = "displayed precision not recoverable; last-digit undefined"
        return f
    digits = [_last_digit_at(v, d) for v, d, r in zip(col.values, col.decimals, col.raw)
              if r is not None and d is not None and not math.isnan(v) and d >= 1]
    n = len(digits)
    if n < 20:
        f.applicable = False
        f.reason = "need >=20 values with >=1 decimal place"
        return f
    # verify-agent T02: if the rounding grid mechanically restricts the last
    # digit (e.g. always .0/.5), the digit set is small for benign reasons.
    if grid.get("coarse") and len(grid.get("last_digit_support", [])) <= 2:
        f.applicable = False
        f.reason = (f"column sits on a coarse grid (last-digit support "
                    f"{grid.get('last_digit_support')}); last-digit non-uniformity is mechanical, not preference")
        return f
    obs = Counter(digits)
    counts = np.array([obs.get(d, 0) for d in range(10)], dtype=float)
    exp = n / 10.0
    chi2 = float(np.sum((counts - exp) ** 2 / exp))
    p = st.chi2_sf(chi2, 9)
    w = st.cohens_w(chi2, n)
    top_digit = int(np.argmax(counts))
    top_share = counts[top_digit] / n
    f.metric = {"n": n, "chi2": round(chi2, 3), "cohens_w": round(w, 4),
                "top_digit": top_digit, "top_share": round(float(top_share), 4),
                "hist": {str(d): int(counts[d]) for d in range(10)}}
    f.p_value = p
    # verify-agent T02: derive the share threshold from a max-cell binomial tail
    # (Bonferroni x10), not a fixed 0.30 constant. Use the smaller of the two p's.
    p_share = min(1.0, 10 * st.binom_sf_inclusive(int(counts[top_digit]), n, 0.1))
    p_eff = min(p, p_share)
    if p_eff < 1e-3 or top_share >= 0.9:
        cells = [c for c, v, d, r in zip(col.coords, col.values, col.decimals, col.raw)
                 if r is not None and d is not None and d >= 1 and not math.isnan(v)
                 and _last_digit_at(v, d) == top_digit]
        f.cells = cells[:50]
        f.sub_score = max(min(1.0, -math.log10(max(p_eff, 1e-300)) / 12.0),
                          (top_share - 0.1) / 0.9)
        f.explanation = (f"列「{col.name}」末位数字「{top_digit}」占 {top_share:.0%}"
                         f"（{int(counts[top_digit])}/{n}），均匀分布期望仅 10%。"
                         f"卡方 p≈{p_eff:.1e}。手填'看起来圆整'的数会泄露数字偏好。")
        f.fp_note = ("货币、计数、仪器粗量化（总是 .0/.5）、百分比/有界列会自然偏离均匀；"
                     "人为四舍五入到 0/5 也会模仿此模式。这是预警而非定论。")
    else:
        f.explanation = f"末位数字接近均匀（p≈{p_eff:.2f}），未见数字偏好。"
    return f


# --------------------------------------------------------------------------
# T03 Identical-decimal-fragment  (陈佺: 64 groups identical past 2 decimals)
# --------------------------------------------------------------------------
def t03_identical_tail(col, klass, grid):
    f = Finding("T03", "相同小数尾 identical 2-decimal tail", col.name, group="digit")
    if klass not in ("continuous-measurement",):
        f.applicable = False
        f.reason = f"needs continuous measurements (column is {klass})"
        return f
    if col.precision_source == "float-repr":
        f.applicable = False
        f.reason = "displayed precision not recoverable"
        return f
    vals = [(v, c) for v, c, d, r in zip(col.values, col.coords, col.decimals, col.raw)
            if r is not None and d is not None and d >= 2 and not math.isnan(v)]
    n = len(vals)
    if n < 20:
        f.applicable = False
        f.reason = "need >=20 values with >=2 decimals"
        return f
    # verify-agent T03: benign coarse grids (.0/.5 etc) repeat tails for
    # innocent reasons -> skip those. But a single-tail concentration on a
    # NON-grid value (.43 everywhere, 陈佺) is the signal, so we gate on the
    # BENIGN-grid flag, not on raw fractional non-uniformity.
    if grid.get("benign_grid"):
        f.applicable = False
        f.reason = (f"column sits on a benign measurement grid "
                    f"(last-digit support {grid.get('last_digit_support')}); tail repetition is mechanical")
        return f
    fracs = [(abs(v) - math.floor(abs(v))) for v, _ in vals]
    _, ks_p = st.ks_uniform_sf(fracs, 0.0, 1.0)
    tails = [_frac_tail2(v) for v, _ in vals]
    cnt = Counter(tails)
    top_tail, top_k = cnt.most_common(1)[0]
    mu = n * 0.01
    # verify-agent T03 (CRITICAL): NEVER use (0.01)^k. Use Poisson tail for the
    # most-overrepresented cell with a look-elsewhere Bonferroni x100 correction.
    p_point = st.poisson_sf_inclusive(top_k, mu)
    p_corr = min(1.0, 100 * p_point)
    # also an omnibus chi-square over the 100 tails
    exp = n / 100.0
    counts = np.array([cnt.get(t, 0) for t in range(100)], dtype=float)
    chi2 = float(np.sum((counts - exp) ** 2 / exp)) if exp > 0 else 0.0
    p_omni = st.chi2_sf(chi2, 99)
    f.metric = {"n": n, "top_tail": f".{top_tail:02d}", "top_count": int(top_k),
                "expected_per_tail": round(mu, 3),
                "poisson_p_corrected": p_corr, "omnibus_chi2_p": p_omni,
                "ks_uniform_p": round(ks_p, 4)}
    f.p_value = p_corr
    if p_corr < 1e-4 and top_k >= 3:
        cells = [c for (v, c), t in zip(vals, tails) if t == top_tail]
        f.cells = cells[:50]
        f.sub_score = min(1.0, -math.log10(max(p_corr, 1e-300)) / 15.0)
        f.explanation = (f"列「{col.name}」有 {top_k} 个值的小数后两位都是「.{top_tail:02d}」，"
                         f"而整数部分各不相同。均匀假设下每种尾数期望仅 {mu:.1f} 个，"
                         f"多重比较校正后 p≈{p_corr:.1e}。")
        f.fp_note = ("比值/归一化/百分比/粗网格数据会自然重复小数尾。"
                     "注意：耿同学传播的 (0.01)^64 概率在统计上不正确（未做多重比较校正），"
                     "本工具给出的是校正后的概率。仅为预警。")
    else:
        f.explanation = f"小数尾分布无显著过度集中（校正 p≈{p_corr:.2f}）。"
    return f


# --------------------------------------------------------------------------
# T04 Fixed inter-column offset / ratio  (王平: two columns differ by 0.3)
# --------------------------------------------------------------------------
def _robust_scale(*arrs):
    pool = np.concatenate([a[~np.isnan(a)] for a in arrs])
    if pool.size == 0:
        return 1.0
    med = np.median(pool)
    mad = np.median(np.abs(pool - med))
    return float(mad if mad > 0 else (np.std(pool) or 1.0))


def t04_fixed_relation(cols, classes):
    """Pairwise; returns a list of Findings (only firing pairs)."""
    out = []
    arrs = [(c, c.values) for c in cols]
    for i in range(len(arrs)):
        for j in range(i + 1, len(arrs)):
            ci, ai = arrs[i]
            cj, aj = arrs[j]
            mask = ~np.isnan(ai) & ~np.isnan(aj)
            n = int(np.count_nonzero(mask))
            if n < 8:
                continue
            a = ai[mask]; b = aj[mask]
            scale = _robust_scale(a, b)
            tol = 0.01 * scale + 1e-12
            d = b - a
            off = float(np.median(d))
            conform = float(np.mean(np.abs(d - off) <= tol))
            rel = None; const = None
            if conform >= 0.95 and abs(off) > tol:
                rel = "constant-offset"; const = off
            else:
                with np.errstate(divide="ignore", invalid="ignore"):
                    r = b / a
                r = r[np.isfinite(r)]
                if r.size >= 8:
                    rmed = float(np.median(r))
                    rconf = float(np.mean(np.abs(r - rmed) <= 0.01 * abs(rmed) + 1e-9))
                    if rconf >= 0.95 and abs(rmed - 1.0) > 1e-6:
                        rel = "constant-ratio"; const = rmed; conform = rconf
            if rel is None:
                continue
            f = Finding("T04", "列间固定差/比 fixed inter-column relation",
                        f"{ci.name} ~ {cj.name}", group="inter-column")
            derived = (classes.get(ci.name) == "derived" or classes.get(cj.name) == "derived")
            f.metric = {"relation": rel, "constant": round(const, 6),
                        "fraction_conforming": round(conform, 4), "n": n,
                        "either_derived": derived}
            base = min(1.0, (conform - 0.9) / 0.1)
            f.sub_score = base * (0.35 if derived else 0.9)  # verify-agent T04: downweight derived
            f.cells = [f"{ci.name}&{cj.name}"]
            f.explanation = (f"列「{ci.name}」与「{cj.name}」在 {conform:.0%} 的行上"
                             f"{'相差恒为' if rel=='constant-offset' else '比值恒为'} "
                             f"{const:.4g}。独立测量的两列几乎不可能有完全固定的关系。")
            f.fp_note = ("单位换算（固定比）、基线+增量/累计（固定差）、派生列都会天然固定相关；"
                         "若任一列疑似派生，本项已大幅降权。")
            if derived:
                f.explanation += "（注：至少一列疑似派生列，可能是合法的确定性关系。）"
            out.append(f)
    return out


# --------------------------------------------------------------------------
# T05 Arithmetic / geometric progression  (苏佳灿: common difference 0.43)
# --------------------------------------------------------------------------
def t05_progression(col, klass, grid):
    findings = []
    if klass in ("design-axis", "id-or-code", "integer-count"):
        f = Finding("T05", "等差/等比数列 arithmetic/geometric progression", col.name, group="progression")
        f.applicable = False
        f.reason = f"excluded column kind ({klass}); design axes are legitimately APs"
        return f
    v = col.values
    coords = col.coords
    grid_step = grid.get("lattice_step")

    def longest_ap(arr, idxs):
        n = len(arr)
        if n < 4:
            return None
        best = None
        i = 0
        while i < n - 1:
            step = arr[i + 1] - arr[i]
            if step == 0:
                i += 1; continue
            j = i + 1
            while j < n - 1 and abs((arr[j + 1] - arr[j]) - step) <= 0.02 * abs(step) + 1e-12:
                j += 1
            run = j - i + 1
            if best is None or run > best[0]:
                best = (run, step, i, j)
            i = j if j > i else i + 1
        return best

    # as-ordered
    mask = ~np.isnan(v)
    arr = v[mask]
    idxs = [c for c, m in zip(coords, mask) if m]
    res = longest_ap(arr.tolist(), idxs)
    fired = False
    if res and res[0] >= 4:
        run, step, i0, i1 = res
        # as-ordered: a genuine AP's step naturally equals the lattice spacing,
        # so we do NOT exclude on grid coincidence here (only the sorted variant does).
        if True:
            f = Finding("T05", "等差数列 arithmetic progression (as-ordered)", col.name, group="progression")
            f.metric = {"run_length": run, "common_difference": round(step, 6), "order": "as-listed"}
            f.sub_score = min(1.0, (run - 3) / 8.0)
            f.cells = idxs[i0:i1 + 1][:50]
            f.explanation = (f"列「{col.name}」从第 {i0+1} 行起连续 {run} 个值构成等差数列，"
                             f"公差恒为 {step:.4g}。连续测量值几乎不会精确等差。")
            f.fp_note = "剂量/时间/稀释/浓度等设计轴本就是等差；本项已排除这类列。仅对'测量结果'列报警。"
            findings.append(f); fired = True
    # sorted variant -- verify-agent: require L>=7 and exact step (CV<0.2%), exclude grid step
    s = np.sort(arr)
    res2 = longest_ap(s.tolist(), None)
    if res2 and res2[0] >= 7:
        run, step, i0, i1 = res2
        grid_coincide = grid_step is not None and abs(abs(step) - grid_step) <= 1e-9
        # exactness: re-check the run has near-zero CV of diffs
        seg = s[i0:i1 + 1]
        diffs = np.diff(seg)
        cv = float(np.std(diffs) / (abs(np.mean(diffs)) + 1e-12))
        if not grid_coincide and cv < 0.002:
            f = Finding("T05s", "等差数列 arithmetic progression (sorted)", col.name, group="progression")
            f.metric = {"run_length": run, "common_difference": round(step, 6), "order": "sorted", "cv_diffs": round(cv, 5)}
            f.sub_score = min(0.8, (run - 6) / 8.0)
            f.explanation = (f"列「{col.name}」排序后有 {run} 个值近乎完美等距（公差 {step:.4g}）。"
                             "真实样本排序后间距通常不会如此规整。")
            f.fp_note = "排序后的稠密/均匀分布数据也可能近似等距；本项要求很长且极精确的游程，仍可能误报。"
            findings.append(f); fired = True
    if not fired:
        f = Finding("T05", "等差/等比数列 arithmetic/geometric progression", col.name, group="progression")
        f.explanation = "未发现可疑的等差/等比游程。"
        findings.append(f)
    return findings if len(findings) > 1 else findings[0]


# --------------------------------------------------------------------------
# T06 Exact-duplicate & duplicate-after-rounding  (康铁邦/邝栋明 红/绿)
# --------------------------------------------------------------------------
def t06_duplicates(cols, classes):
    f = Finding("T06", "精确重复+四舍五入后重复 duplicate cells (red/green)", "<table>", group="duplication")
    # gather continuous cells only
    items = []  # (value, coord, dec)
    for c in cols:
        if classes.get(c.name) not in ("continuous-measurement", "bounded-or-percentage"):
            continue
        for v, crd, d, r in zip(c.values, c.coords, c.decimals, c.raw):
            if r is None or math.isnan(v):
                continue
            items.append((v, crd, d if d is not None else 0))
    n = len(items)
    if n < 12:
        f.applicable = False
        f.reason = "fewer than 12 continuous cells to compare"
        return f

    # ---- RED: exact duplicates, but ONLY of HIGH-ENTROPY values. -----------
    # verify-agent T06: low-precision continuous data duplicate naturally after
    # rounding (Normal rounded to 2dp), so exact-dup COUNT is meaningless. We
    # restrict RED to values printed with >=3 decimals and score the largest
    # cluster via a Poisson tail against grid occupancy, look-elsewhere
    # corrected. Coarse (<=2dp) duplicates are deferred to T07.
    hi = [(v, crd, d) for (v, crd, d) in items
          if d is not None and d >= 3 and round(v, 10) not in (0.0, 1.0, 100.0)]
    red_score = 0.0
    red_cells = []
    red_count = 0
    red_clusters = 0
    red_maxcluster = 0
    red_p = None
    if len(hi) >= 12:
        hv = np.array([x[0] for x in hi])
        rng = float(np.max(hv) - np.min(hv))
        prec = max([x[2] for x in hi])
        grid = 10.0 ** (-prec)
        D = max(1.0, rng / grid)
        mu = len(hv) / D
        by_val = {}
        for v, crd, d in hi:
            by_val.setdefault(round(v, 10), []).append(crd)
        red = {k: c for k, c in by_val.items() if len(c) > 1}
        red_clusters = len(red)
        red_count = sum(len(c) for c in red.values())
        if red:
            red_maxcluster = max(len(c) for c in red.values())
            p_point = st.poisson_sf_inclusive(red_maxcluster, mu)
            red_p = min(1.0, D * p_point)
            red_cells = [cc for cl in red.values() for cc in cl]
            if red_p < 1e-4 and red_maxcluster >= 2:
                red_score = min(1.0, -math.log10(max(red_p, 1e-300)) / 12.0)

    # ---- GREEN: equal after dropping one decimal but not before, EXCESS only.
    vals = np.array([it[0] for it in items])
    decs = [it[2] for it in items]
    kdec = max([d for d in decs if d is not None], default=2)
    kdrop = max(kdec - 1, 0)
    rounded = np.round(vals, kdrop)
    green_pairs = 0
    by_round = {}
    for idx, rv in enumerate(rounded):
        by_round.setdefault(round(float(rv), 10), []).append(idx)
    green_cells = []
    for rv, idxs in by_round.items():
        if len(idxs) < 2:
            continue
        for a_i in range(len(idxs)):
            for b_i in range(a_i + 1, len(idxs)):
                if round(vals[idxs[a_i]], 10) != round(vals[idxs[b_i]], 10):
                    green_pairs += 1
                    if len(green_cells) < 50:
                        green_cells.append(f"{items[idxs[a_i]][1]}~{items[idxs[b_i]][1]}")
    uniq_round = len(by_round)
    exp_green = (n * (n - 1) / 2.0) / max(uniq_round, 1)
    excess_green = max(0.0, green_pairs - exp_green)

    f.metric = {"n_cells": n, "high_entropy_cells": len(hi),
                "red_clusters": red_clusters, "red_cells": red_count,
                "red_max_cluster": red_maxcluster, "red_p_corrected": red_p,
                "green_pairs": green_pairs, "expected_green": round(exp_green, 1),
                "excess_green": round(excess_green, 1)}
    f.p_value = red_p
    score = red_score
    if red_score > 0:
        f.cells.extend(red_cells[:30])
    if excess_green > max(20.0, 2.0 * exp_green):
        score = max(score, min(0.6, excess_green / max(20.0, n)))
        f.cells.extend(green_cells[:20])
    f.sub_score = score
    if score > 0:
        parts = []
        if red_score > 0:
            parts.append(f"{red_count} 个高精度值精确重复（最大簇 {red_maxcluster} 个，校正 p\u2248{red_p:.1e}）")
        if score > red_score:
            parts.append(f"{green_pairs} 对去掉一位小数后才相同（期望约 {exp_green:.0f} 对）")
        f.explanation = "表中连续测量单元里发现 " + "；".join(parts) + "。复制后微调末位是常见伪造手法。"
        f.fp_note = ("小整数、百分比、对照值、查表/合并产物会天然重复；红色仅针对小数位\u22653的高熵值并按网格期望校正，"
                     "绿色仅统计远超生日悖论期望的部分。低精度的单列重复请见 T07。仅为预警。")
    else:
        f.explanation = "连续单元的精确/近似重复在期望范围内。"
    return f



# --------------------------------------------------------------------------
# T07 Near-degenerate column  (苏佳灿: 13 values, 8 identical)
# --------------------------------------------------------------------------
def t07_degenerate(col, klass, grid):
    f = Finding("T07", "单列过多相同 near-degenerate column", col.name, group="duplication")
    if klass not in ("continuous-measurement",):
        f.applicable = False
        f.reason = f"only continuous measurements (column is {klass})"
        return f
    v = col.numeric_values
    n = v.size
    if n < 5:
        f.applicable = False
        f.reason = "need >=5 values"
        return f
    vals, counts = np.unique(np.round(v, 10), return_counts=True)
    modal_count = int(np.max(counts))
    modal_val = float(vals[int(np.argmax(counts))])
    exact_frac = modal_count / n
    cv = float(np.std(v) / (abs(np.mean(v)) + 1e-12))
    # last-2-decimal match fraction (only when precision recoverable)
    tail_frac = None
    if col.precision_source != "float-repr":
        tails = [_frac_tail2(x) for x, d, r in zip(col.values, col.decimals, col.raw)
                 if r is not None and d is not None and d >= 2 and not math.isnan(x)]
        if len(tails) >= 5:
            tc = Counter(tails)
            tail_frac = tc.most_common(1)[0][1] / len(tails)
    f.metric = {"n": n, "modal_count": modal_count, "exact_dup_fraction": round(exact_frac, 4),
                "cv": round(cv, 4), "last2_match_fraction": (round(tail_frac, 4) if tail_frac else None)}
    near_bound = abs(modal_val) < 1e-9 or abs(modal_val - 1.0) < 1e-9 or abs(modal_val - 100.0) < 1e-9
    fired = (exact_frac >= 0.6 and n >= 6) or (tail_frac is not None and tail_frac >= 0.85)
    if fired and not near_bound:
        cells = [c for x, c in zip(np.round(col.values, 10), col.coords) if x == round(modal_val, 10)]
        f.cells = cells[:50]
        f.sub_score = min(1.0, max(exact_frac, tail_frac or 0) )
        f.explanation = (f"列「{col.name}」共 {n} 个值，其中 {modal_count} 个完全相同"
                         f"（{exact_frac:.0%}）"
                         + (f"，{tail_frac:.0%} 个后两位小数相同" if tail_frac else "")
                         + "。真实生物学重复应当离散。")
        f.fp_note = ("对照组、归一化到1、饱和/检测限封顶的列会天然重复；近 0/1/100% 边界已降级。仅为预警。"
                     if not near_bound else "")
    else:
        f.explanation = "单列重复程度在正常范围内。"
        if near_bound:
            f.explanation += "（众数值接近自然边界，已降级。）"
    return f
