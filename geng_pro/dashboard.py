"""Build a single self-contained HTML dashboard from the results/ directory.

PAPER-CENTRIC ONLY: rows are papers, never people. No author aggregation,
no per-institution ranking, no leaderboard of individuals. Top shows
how many papers scanned and how many carry a warning; each row links out
to the paper and opens an in-page detail view.
"""
from __future__ import annotations

import glob
import html
import json
import os

BANDS = ["GREEN", "YELLOW", "ORANGE", "RED", "ERROR"]
BAND_ZH = {"GREEN": "正常", "YELLOW": "留意", "ORANGE": "预警", "RED": "强预警", "ERROR": "解析失败"}
BAND_COLOR = {"GREEN": "#16a34a", "YELLOW": "#ca8a04", "ORANGE": "#ea580c", "RED": "#dc2626", "ERROR": "#6b7280"}


def _load_results(results_dir):
    out = []
    for p in sorted(glob.glob(os.path.join(results_dir, "*.json"))):
        if os.path.basename(p) == "dashboard.json":
            continue
        try:
            out.append(json.load(open(p, encoding="utf-8")))
        except Exception:
            continue
    return out


def _paper_row(r):
    meta = r.get("meta", {}) or {}
    title = meta.get("title") or r.get("file_name") or r.get("id") or "(无标题)"
    url = meta.get("url") or meta.get("doi_url") or (f"https://doi.org/{meta['doi']}" if meta.get("doi") else None)
    band = r.get("file_band", "ERROR")
    score = r.get("file_score_0_100", 0)
    # brief problem summary: top firing flags across sheets
    flags = []
    for s in r.get("sheets", []):
        for t in s.get("tests", []):
            if t.get("applicable") and t.get("sub_score", 0) > 0:
                flags.append((t["sub_score"], f"{t['test_id']} {t['name'].split(' ')[0]}"))
    flags.sort(reverse=True)
    brief = "、".join(name for _, name in flags[:3]) if flags else "—"
    return {"id": r.get("id") or r.get("file_name"), "title": title, "url": url,
            "band": band, "score": score, "brief": brief, "raw": r}


def build_dashboard(results_dir, out_path):
    results = _load_results(results_dir)
    rows = [_paper_row(r) for r in results]
    rows.sort(key=lambda x: (-{"RED": 4, "ORANGE": 3, "YELLOW": 2, "GREEN": 1, "ERROR": 0}.get(x["band"], 0), -x["score"]))
    n = len(rows)
    counts = {b: sum(1 for r in rows if r["band"] == b) for b in BANDS}
    need_review = counts["ORANGE"] + counts["RED"]   # 建议复核
    flagged = need_review

    details_json = json.dumps({r["id"]: r["raw"] for r in rows}, ensure_ascii=False)

    row_html = []
    for r in rows:
        c = BAND_COLOR[r["band"]]
        link = (f'<a href="{html.escape(r["url"])}" target="_blank" rel="noopener">{html.escape(r["title"])}</a>'
                if r["url"] else html.escape(r["title"]))
        row_html.append(f"""<tr onclick="showDetail('{html.escape(str(r["id"]))}')">
  <td class="title">{link}</td>
  <td><span class="badge" style="background:{c}">{BAND_ZH[r['band']]}</span></td>
  <td class="score"><div class="bar"><div class="fill" style="width:{r['score']}%;background:{c}"></div></div><span>{r['score']}</span></td>
  <td class="brief">{html.escape(r['brief'])}</td>
  <td class="more">详情 ›</td>
</tr>""")

    doc = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>geng-pro · 论文数据筛查面板</title>
<style>
:root{{--bg:#0b0e14;--card:#151a23;--line:#232a36;--fg:#e6e9ef;--mut:#8b95a7}}
*{{box-sizing:border-box}}
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Segoe UI",sans-serif;background:var(--bg);color:var(--fg)}}
.wrap{{max-width:1080px;margin:0 auto;padding:32px 20px 80px}}
h1{{font-size:22px;margin:0 0 4px}}
.sub{{color:var(--mut);font-size:13px;margin-bottom:24px}}
.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:14px}}
.stat{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px}}
.stat .num{{font-size:34px;font-weight:700;line-height:1}}
.stat .lab{{color:var(--mut);font-size:13px;margin-top:6px}}
.disclaimer{{background:#1a1408;border:1px solid #3a2e10;color:#e8c97a;font-size:12.5px;border-radius:10px;padding:10px 14px;margin:16px 0 24px}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}}
th,td{{text-align:left;padding:12px 14px;border-bottom:1px solid var(--line);font-size:13.5px;vertical-align:middle}}
th{{color:var(--mut);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}}
tbody tr{{cursor:pointer;transition:background .12s}}
tbody tr:hover{{background:#1b2230}}
td.title a{{color:#7aa2f7;text-decoration:none}}
td.title a:hover{{text-decoration:underline}}
.badge{{color:#fff;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap}}
.score{{display:flex;align-items:center;gap:8px;min-width:120px}}
.bar{{flex:1;height:6px;background:#222a38;border-radius:99px;overflow:hidden}}
.fill{{height:100%}}
.brief{{color:var(--mut)}}
.more{{color:var(--mut);text-align:right;white-space:nowrap}}
.overlay{{position:fixed;inset:0;background:rgba(0,0,0,.6);display:none;align-items:flex-start;justify-content:center;padding:40px 16px;overflow:auto;z-index:10}}
.overlay.on{{display:flex}}
.panel{{background:var(--card);border:1px solid var(--line);border-radius:16px;max-width:820px;width:100%;padding:24px 26px}}
.panel h2{{margin:0 0 2px;font-size:18px}}
.panel .close{{float:right;cursor:pointer;color:var(--mut);font-size:22px;line-height:1}}
.flag{{border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0;background:#10151d}}
.flag .ttl{{font-weight:600;margin-bottom:4px}}
.flag .meta{{color:var(--mut);font-size:12px;margin-top:6px;word-break:break-all}}
.flag .fp{{color:#e8c97a;font-size:12px;margin-top:8px}}
.kv{{color:var(--mut);font-size:12.5px;margin:8px 0}}
code{{background:#0b0e14;padding:1px 5px;border-radius:5px;font-size:12px}}
.empty{{color:var(--mut);padding:40px;text-align:center}}
</style></head>
<body><div class="wrap">
<h1>geng-pro · 论文数据筛查面板</h1>
<div class="sub">只针对论文数据本身，不针对任何个人 · 全部为统计预警，非定论</div>

<div class="stats">
  <div class="stat"><div class="num">{n}</div><div class="lab">已查论文</div></div>
  <div class="stat"><div class="num" style="color:{BAND_COLOR['ORANGE']}">{need_review}</div><div class="lab">需人工复核 (预警+强预警)</div></div>
  <div class="stat"><div class="num" style="color:{BAND_COLOR['RED']}">{counts['RED']}</div><div class="lab">强预警</div></div>
  <div class="stat"><div class="num" style="color:{BAND_COLOR['YELLOW']}">{counts['YELLOW']}</div><div class="lab">留意 (个别小迹象)</div></div>
</div>
<div class="disclaimer">⚠ 本面板所有结果均为统计学筛查预警，统计异常也可能源自笔误、四舍五入、未披露的样本剔除、单位错误或合法派生列。请人工复核，切勿据此公开指控；如需追究请走期刊/机构科研诚信办公室(RIO)保密渠道。</div>

{"<table><thead><tr><th>论文</th><th>预警</th><th>可疑度</th><th>简要问题</th><th></th></tr></thead><tbody>" + chr(10).join(row_html) + "</tbody></table>" if rows else '<div class="empty">尚无扫描结果。运行 <code>geng-pro queue-next</code> 后再生成面板。</div>'}

</div>
<div class="overlay" id="ov" onclick="if(event.target===this)this.classList.remove('on')">
  <div class="panel" id="panel"></div>
</div>
<script>
const DATA = {details_json};
const BAND_ZH = {json.dumps(BAND_ZH, ensure_ascii=False)};
const BAND_COLOR = {json.dumps(BAND_COLOR, ensure_ascii=False)};
function esc(s){{return String(s).replace(/[&<>]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;'}}[c]))}}
function showDetail(id){{
  const r = DATA[id]; if(!r) return;
  const meta = r.meta||{{}};
  const title = meta.title || r.file_name || id;
  let h = `<span class="close" onclick="document.getElementById('ov').classList.remove('on')">×</span>`;
  h += `<h2>${{esc(title)}}</h2>`;
  if(meta.url||meta.doi) h += `<div class="kv"><a href="${{esc(meta.url||('https://doi.org/'+meta.doi))}}" target="_blank">${{esc(meta.url||meta.doi)}}</a></div>`;
  const band = r.file_band||'ERROR';
  h += `<div class="kv">整体: <span class="badge" style="background:${{BAND_COLOR[band]}};color:#fff">${{BAND_ZH[band]}}</span> 可疑度 ${{r.file_score_0_100||0}}/100</div>`;
  (r.sheets||[]).forEach(s=>{{
    const ov = s.overall||{{}};
    h += `<div class="kv"><b>工作表「${{esc(s.sheet)}}」</b> — ${{esc(ov.recommendation||'')}}</div>`;
    const fired = (s.tests||[]).filter(t=>t.applicable && t.sub_score>0).sort((a,b)=>b.sub_score-a.sub_score);
    if(!fired.length) h += `<div class="kv">未触发异常。</div>`;
    fired.forEach(t=>{{
      h += `<div class="flag"><div class="ttl">${{esc(t.test_id)}} ${{esc(t.name)}} <span style="color:${{BAND_COLOR[band]}}">[可疑度 ${{t.sub_score.toFixed(2)}}]</span></div>`;
      h += `<div>${{esc(t.explanation)}}</div>`;
      if(t.p_value!=null) h += `<div class="meta">p 值: ${{Number(t.p_value).toExponential(2)}}</div>`;
      if(t.cells&&t.cells.length) h += `<div class="meta">涉及单元格: ${{esc(t.cells.slice(0,16).join(', '))}}${{t.cells.length>16?' …('+t.cells.length+')':''}}</div>`;
      if(t.fp_note) h += `<div class="fp">⚠ 误报提示: ${{esc(t.fp_note)}}</div>`;
      h += `</div>`;
    }});
  }});
  h += `<div class="kv" style="margin-top:18px;color:#e8c97a">⚠ 筛查预警，非定论。仅针对论文数据，不针对个人。</div>`;
  document.getElementById('panel').innerHTML = h;
  document.getElementById('ov').classList.add('on');
}}
</script>
</body></html>"""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(doc)
    return n, flagged
