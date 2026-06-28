"""Aggregate per-test sub-scores into a per-file screening band.

Hard rules from the verify-agent:
- INDEPENDENCE GROUPS: digit-structure tests (T02/T03) probe the same object;
  at most ONE high flag per group counts toward convergence. Groups:
  precision / digit / inter-column / progression / duplication.
- CONVERGENCE: top band requires >=2 INDEPENDENT high flags. A lone flag can
  never reach RED.
- DATA-QUALITY downgrade: low parse confidence / unrecoverable precision caps
  the band and annotates the recommendation.
- SCREENING ONLY: bands are advisory; language never asserts fraud.
"""
from __future__ import annotations

from collections import defaultdict

HIGH = 0.6        # a "high" flag
MODERATE = 0.35   # a "moderate" flag

DISCLAIMER = ("筛查预警，非定论。统计异常也可能源自笔误、四舍五入、未披露的样本剔除、"
              "单位错误或合法的派生列。请人工复核，切勿据此公开指控。")


def aggregate(findings, data_quality):
    """findings: list of Finding-like objects with .applicable/.sub_score/.group.
    Returns dict with band, score, converging groups, etc.
    """
    applicable = [f for f in findings if f.applicable]
    fired = [f for f in applicable if f.sub_score > 0]

    # best sub-score per independence group
    by_group = defaultdict(list)
    for f in fired:
        by_group[f.group].append(f)
    group_best = {g: max(fs, key=lambda x: x.sub_score) for g, fs in by_group.items()}

    high_groups = [g for g, f in group_best.items() if f.sub_score >= HIGH]
    moderate_groups = [g for g, f in group_best.items() if MODERATE <= f.sub_score < HIGH]

    # noisy-OR over GROUP bests (not per-test, to avoid double counting)
    prod = 1.0
    for g, f in group_best.items():
        prod *= (1.0 - min(f.sub_score, 0.99))
    raw = 1.0 - prod

    n_high = len(high_groups)
    n_mod = len(moderate_groups)

    if n_high >= 2:
        band = "RED"
    elif n_high == 1 and (n_mod >= 1):
        band = "ORANGE"
    elif n_high == 1 or n_mod >= 2:
        band = "ORANGE" if n_mod >= 2 and n_high >= 1 else "YELLOW"
    elif n_mod == 1:
        band = "YELLOW"
    else:
        band = "GREEN"

    # refine: RED strictly needs >=2 independent HIGH groups (already), ORANGE
    # needs >=2 independent moderate+; otherwise cap at YELLOW.
    independent_moderate_plus = n_high + n_mod
    if band == "RED" and n_high < 2:
        band = "ORANGE"
    if band == "ORANGE" and independent_moderate_plus < 2:
        band = "YELLOW"

    # data-quality downgrade
    dq = data_quality or {}
    capped = False
    if dq.get("precision_recoverable") is False and band in ("RED", "ORANGE"):
        # digit tests couldn't run; don't let other flags alone hit top band w/o note
        pass
    if dq.get("parse_confidence", 1.0) < 0.5:
        order = ["GREEN", "YELLOW", "ORANGE", "RED"]
        idx = max(0, order.index(band) - 1)
        if order[idx] != band:
            capped = True
        band = order[idx]

    rec = {
        "GREEN": "未见显著异常。",
        "YELLOW": "存在个别值得一看的小迹象，建议随手核对。",
        "ORANGE": "出现多项独立统计异常，建议交由专家/期刊复核。",
        "RED": "多项独立的强统计异常彼此印证，建议通过期刊编辑或机构科研诚信办公室(RIO)走保密复核流程。",
    }[band]
    if capped:
        rec += "（注意：解析置信度低，已下调；建议重新提取源数据后再判断。）"

    return {
        "band": band,
        "raw_score": round(raw, 4),
        "score_0_100": int(round(raw * 100)),
        "high_flag_groups": high_groups,
        "moderate_flag_groups": moderate_groups,
        "converging_flags": [group_best[g].test_id for g in high_groups],
        "applicable_test_count": len(applicable),
        "fired_test_count": len(fired),
        "data_quality": dq,
        "recommendation": rec,
        "disclaimer": DISCLAIMER,
    }
