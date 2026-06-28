"""Data pipeline (task#4): resolve candidate papers from OpenAlex and fetch
tabular supplementary material (Springer/Nature source-data .xlsx), then hand
off to scan_paper for a single per-paper suspicion score.

Only OPEN-ACCESS papers whose SI is machine-readable tabular data (.xlsx/.xls/.csv)
are scannable. Most SI is paywalled or PDF/figures -> NOT scannable. Coverage is
reported honestly; nothing is silently assumed clean or silently skipped.
"""
from __future__ import annotations

import json
import os
import re
import ssl
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

GENG_HOME = os.path.expanduser("~/.geng")
PAPERS_DIR = os.path.join(GENG_HOME, "papers")
RESULTS_DIR = os.path.join(GENG_HOME, "results")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
# OpenAlex "polite pool" mailto. Set GENG_MAILTO to your own address for
# better rate limits; the placeholder works but is not the polite pool.
MAILTO = os.environ.get("GENG_MAILTO", "you@example.com")
_CTX = ssl.create_default_context()

# 39 985-project universities, OpenAlex IDs verified live against OpenAlex.
INSTITUTIONS = {
    "I99065089": "清华大学", "I20231570": "北京大学", "I78988378": "中国人民大学",
    "I82880672": "北京航空航天大学", "I125839683": "北京理工大学", "I52158045": "中国农业大学",
    "I25254941": "北京师范大学", "I145897649": "中央民族大学", "I205237279": "南开大学",
    "I162868743": "天津大学", "I27357992": "大连理工大学", "I9224756": "东北大学",
    "I194450716": "吉林大学", "I204983213": "哈尔滨工业大学", "I24943067": "复旦大学",
    "I116953780": "同济大学", "I183067930": "上海交通大学", "I66867065": "华东师范大学",
    "I881766915": "南京大学", "I76569877": "东南大学", "I76130692": "浙江大学",
    "I126520041": "中国科学技术大学", "I191208505": "厦门大学", "I154099455": "山东大学",
    "I59028903": "中国海洋大学", "I37461747": "武汉大学", "I47720641": "华中科技大学",
    "I16609230": "湖南大学", "I139660479": "中南大学", "I157773358": "中山大学",
    "I90610280": "华南理工大学", "I24185976": "四川大学", "I158842170": "重庆大学",
    "I150229711": "电子科技大学", "I87445476": "西安交通大学", "I17145004": "西北工业大学",
    "I76214153": "兰州大学", "I170215575": "国防科技大学", "I89652312": "西北农林科技大学",
}
# OpenAlex fields covering 生物口 + 医学口
BIOMED_FIELDS = ["fields/11", "fields/13", "fields/24", "fields/27", "fields/28"]
# Springer/Nature OA journals that ship source-data .xlsx (highest SI hit-rate)
SOURCE_DATA_JOURNALS = {
    "S64187185": "Nature Communications",
    "S196734849": "Scientific Reports",
    "S137773608": "Nature",
}


def _slug(doi):
    return re.sub(r"[^0-9a-zA-Z._-]", "_", doi.split("/")[-1])


def _get(url, timeout=45, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
        data = r.read()
    return data if binary else data.decode("utf-8", "replace")


def resolve(per_inst=8, since="2022-01-01", journals=None, institutions=None):
    """Return candidate OA bio/med papers across target 985 institutions."""
    journals = journals or list(SOURCE_DATA_JOURNALS)
    institutions = institutions or list(INSTITUTIONS)
    out, seen = [], set()
    for inst in institutions:
        flt = ",".join([
            f"authorships.institutions.lineage:{inst}",
            f"primary_topic.field.id:{'|'.join(BIOMED_FIELDS)}",
            f"primary_location.source.id:{'|'.join(journals)}",
            "is_oa:true", "has_doi:true",
            f"from_publication_date:{since}",
        ])
        url = (f"https://api.openalex.org/works?filter={urllib.parse.quote(flt, safe=':|,')}"
               f"&per-page={per_inst}&sort=cited_by_count:desc&mailto={MAILTO}")
        try:
            d = json.loads(_get(url, timeout=40))
        except Exception as e:
            sys.stderr.write(f"resolve ERR {inst}: {e}\n")
            continue
        for w in d.get("results", []):
            doi = (w.get("doi") or "").replace("https://doi.org/", "")
            if not doi or doi in seen:
                continue
            seen.add(doi)
            src = ((w.get("primary_location") or {}).get("source") or {})
            pt = (w.get("primary_topic") or {})
            out.append({
                "doi": doi, "title": w.get("display_name", "")[:200],
                "journal": src.get("display_name", ""), "year": w.get("publication_year"),
                "cited_by": w.get("cited_by_count"),
                "institution": INSTITUTIONS.get(inst, inst),
                "field": (pt.get("field") or {}).get("display_name", ""),
                "openalex": w.get("id"),
            })
    return out


def fetch_si(doi, dest):
    """Download Springer/Nature source-data tabular SI for a DOI into dest.
    Returns (list_of_paths, note). Empty list if none / not Springer."""
    suffix = doi.split("/")[-1]
    art = "https://www.nature.com/articles/" + suffix
    try:
        html = _get(art, timeout=45)
    except Exception as e:
        return [], f"article fetch failed: {e}"
    pat = r'https://static-content\.springer\.com/[^"\'<> ]*?MOESM\d+_ESM\.(?:xlsx|xls|csv)'
    urls = sorted(set(re.findall(pat, html)))
    if not urls:
        return [], "no tabular SI (.xlsx/.xls/.csv) on article page"
    os.makedirs(dest, exist_ok=True)
    got = []
    for u in urls:
        fp = os.path.join(dest, u.split("/")[-1])
        try:
            with open(fp, "wb") as f:
                f.write(_get(u, timeout=90, binary=True))
            got.append(fp)
        except Exception as e:
            sys.stderr.write(f"  dl fail {u.split('/')[-1]}: {e}\n")
    return got, ("ok" if got else "all downloads failed")


def fetch_scan(doi, meta=None, persist=True):
    """One-shot: fetch SI for a DOI -> a single paper suspicion score (compact).
    Full per-paper report (every test/column/explanation) is persisted to disk."""
    from .scan import scan_paper
    meta = meta or {"doi": doi}
    slug = _slug(doi)
    dest = os.path.join(PAPERS_DIR, slug)
    files, note = fetch_si(doi, dest)
    compact = {"doi": doi, "title": meta.get("title"), "journal": meta.get("journal"),
               "year": meta.get("year"), "cited_by": meta.get("cited_by"),
               "institution": meta.get("institution"), "field": meta.get("field"),
               "openalex": meta.get("openalex")}
    if not files:
        compact.update({"scannable": False, "reason": note, "paper_band": "N/A",
                        "paper_score_0_100": None, "anomaly_types": [],
                        "flagged_files": 0, "red_files": 0, "n_files": 0})
        if persist:
            _persist(slug, {**compact, "files": []})
        return compact
    full = scan_paper(files, tier="core", paper_meta=meta)
    compact.update({"scannable": True, "reason": "ok", "n_files": full["n_files"],
                    "flagged_files": full["flagged_files"], "red_files": full["red_files"],
                    "total_fired": full["total_fired"], "anomaly_types": full["anomaly_types"],
                    "paper_band": full["paper_band"],
                    "paper_score_0_100": full["paper_score_0_100"], "si_dir": dest})
    if persist:
        _persist(slug, {**compact, "full": full})
    return compact


def _persist(slug, rec):
    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(os.path.join(RESULTS_DIR, slug + ".json"), "w") as f:
        json.dump(rec, f, ensure_ascii=False)


def school(inst_id, per_inst=8, workers=4):
    """Resolve + fetch + scan all bio/med OA candidate papers for one institution.
    Returns a COMPACT per-school record; full reports are persisted to disk."""
    cands = resolve(per_inst=per_inst, institutions=[inst_id])

    def work(x):
        try:
            return fetch_scan(x["doi"], x)
        except Exception as e:
            return {"doi": x.get("doi"), "title": x.get("title"),
                    "institution": x.get("institution"), "scannable": False,
                    "reason": f"error: {e}", "paper_band": "N/A",
                    "paper_score_0_100": None, "anomaly_types": []}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        papers = list(ex.map(work, cands))
    n_scan = sum(1 for p in papers if p.get("scannable"))
    return {"institution": INSTITUTIONS.get(inst_id, inst_id), "inst_id": inst_id,
            "n_candidates": len(cands), "n_scannable": n_scan, "papers": papers}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "resolve"
    if cmd == "resolve":
        per = int(sys.argv[2]) if len(sys.argv) > 2 else 8
        cands = resolve(per_inst=per)
        print(json.dumps(cands, ensure_ascii=False))
        sys.stderr.write(f"resolved {len(cands)} candidate papers\n")
    elif cmd == "school":
        inst = sys.argv[2]
        per = int(sys.argv[3]) if len(sys.argv) > 3 else 8
        print(json.dumps(school(inst, per_inst=per), ensure_ascii=False))
    elif cmd == "schoolrun":
        inst = sys.argv[2]
        per = int(sys.argv[3]) if len(sys.argv) > 3 else 8
        res = school(inst, per_inst=per)
        sch_dir = os.path.join(GENG_HOME, "schools")
        os.makedirs(sch_dir, exist_ok=True)
        with open(os.path.join(sch_dir, inst + ".json"), "w") as f:
            json.dump(res, f, ensure_ascii=False)
        bands = [p.get("paper_band") for p in res["papers"]]
        print(json.dumps({
            "institution": res["institution"], "inst_id": inst,
            "n_candidates": res["n_candidates"], "n_scannable": res["n_scannable"],
            "n_red": bands.count("RED"), "n_orange": bands.count("ORANGE"),
            "n_yellow": bands.count("YELLOW"), "n_green": bands.count("GREEN"),
        }, ensure_ascii=False))
    elif cmd == "fetchscan":
        doi = sys.argv[2]
        meta = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
        print(json.dumps(fetch_scan(doi, meta), ensure_ascii=False))
