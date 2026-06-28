"""Render a scan-result dict as a human-readable text report.

Mirrors 耿同学's design goal: a layperson can verify by eye. Every band is
suffixed 'screening flag, not proof'; every firing flag lists its FP note.
"""
from __future__ import annotations

BAND_LABEL = {
    "GREEN": "正常 GREEN",
    "YELLOW": "留意 YELLOW",
    "ORANGE": "预警 ORANGE",
    "RED": "强预警 RED",
}
BAND_MARK = {"GREEN": "[正常]", "YELLOW": "[留意]", "ORANGE": "[预警]", "RED": "[强预警]"}


def render(result, color=False):
    L = []
    L.append("=" * 70)
    L.append(f"geng-pro 数据完整性筛查报告  v{result['version']}")
    L.append(f"文件: {result['file_name']}")
    L.append(f"整体: {BAND_MARK[result['file_band']]} {BAND_LABEL[result['file_band']]}"
             f"  可疑度 {result['file_score_0_100']}/100  —— 筛查预警，非定论")
    L.append("=" * 70)
    for sh in result["sheets"]:
        ov = sh["overall"]
        L.append("")
        L.append(f"▸ 工作表「{sh['sheet']}」: {BAND_MARK[ov['band']]} {BAND_LABEL[ov['band']]}"
                 f"  可疑度 {ov['score_0_100']}/100")
        L.append(f"  {ov['recommendation']}")
        if ov["converging_flags"]:
            L.append(f"  相互印证的检测: {', '.join(ov['converging_flags'])}")
        L.append(f"  适用检测 {ov['applicable_test_count']} 项，触发 {ov['fired_test_count']} 项")
        # column map
        L.append("  列分类:")
        for c in sh["columns"]:
            L.append(f"    - {c['name']}: {c['classified_as']}"
                     f" (n={c['n']}, 精度来源={c['precision_source']})")
        # firing flags, sorted by sub_score
        fired = [t for t in sh["tests"] if t["applicable"] and t["sub_score"] > 0]
        fired.sort(key=lambda t: -t["sub_score"])
        if fired:
            L.append("  触发的异常 (按可疑度排序):")
            for t in fired:
                L.append(f"  ┌ {t['test_id']} {t['name']}  [可疑度 {t['sub_score']:.2f}]")
                L.append(f"  │ 列: {t['column']}")
                L.append(f"  │ {t['explanation']}")
                if t.get("p_value") is not None:
                    L.append(f"  │ p 值: {t['p_value']:.2e}")
                if t["cells"]:
                    shown = ", ".join(t["cells"][:12])
                    more = f" …(共{len(t['cells'])})" if len(t["cells"]) > 12 else ""
                    L.append(f"  │ 涉及单元格: {shown}{more}")
                if t["fp_note"]:
                    L.append(f"  └ ⚠ 误报提示: {t['fp_note']}")
                else:
                    L.append(f"  └")
        else:
            L.append("  未触发任何异常检测。")
        # not-applicable summary
        na = [t for t in sh["tests"] if not t["applicable"]]
        if na:
            L.append(f"  不适用检测: " + "; ".join(f"{t['test_id']}({t['reason']})" for t in na[:8]))
    L.append("")
    L.append("─" * 70)
    L.append("⚠ " + result["disclaimer"])
    L.append("  本报告仅针对论文数据本身，不对任何个人作出判断。如需追究，请通过期刊编辑")
    L.append("  或机构科研诚信办公室(RIO)走保密复核流程 (COPE 规范)，切勿公开指控。")
    L.append("─" * 70)
    return "\n".join(L)
