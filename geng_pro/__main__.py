"""geng-pro CLI.

  geng-pro scan <file> [--json] [--sheet S] [--out F]
  geng-pro tests [--json]
  geng-pro selftest
  geng-pro queue-next [--queue Q] [--results-dir D]   # Ralph-loop entry: process ONE pending item
  geng-pro queue-status [--queue Q]
  geng-pro dashboard [--results-dir D] [--out F]      # build the paper-only dashboard
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

from . import __version__
from .scan import scan_file
from .report import render

HOME = os.path.expanduser("~/.geng")
DEFAULT_RESULTS = os.path.join(HOME, "results")
DEFAULT_QUEUE = os.path.join(HOME, "queue.jsonl")


def _ensure(d):
    os.makedirs(d, exist_ok=True)
    return d


def cmd_scan(args):
    res = scan_file(args.file, tier=args.tier, sheet_name=args.sheet)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(render(res))
    return 0


def cmd_tests(args):
    from .battery_doc import BATTERY
    if args.json:
        print(json.dumps(BATTERY, ensure_ascii=False, indent=2))
    else:
        for t in BATTERY:
            print(f"[{t['tier']:>14}] {t['id']:5} {t['name']}")
            print(f"                 抓: {t['flags']}")
    return 0


def cmd_selftest(args):
    from .selftest import run_selftest
    return run_selftest()


def _record_id(rec):
    return rec.get("id") or rec.get("doi") or rec.get("file") or rec.get("url")


def _safe_name(s):
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(s))[:120]


def cmd_queue_next(args):
    """Ralph-loop entry point: take the next pending item, scan it, write result,
    mark done. Idempotent: re-running skips already-done items."""
    queue = args.queue or DEFAULT_QUEUE
    results_dir = _ensure(args.results_dir or DEFAULT_RESULTS)
    if not os.path.exists(queue):
        print(json.dumps({"status": "no-queue", "queue": queue}, ensure_ascii=False))
        return 0
    items = []
    with open(queue, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    done_ids = {os.path.splitext(os.path.basename(p))[0]
                for p in glob.glob(os.path.join(results_dir, "*.json"))}
    pending = [r for r in items if _safe_name(_record_id(r)) not in done_ids]
    if not pending:
        print(json.dumps({"status": "all-done", "total": len(items),
                          "done": len(done_ids)}, ensure_ascii=False))
        return 0
    rec = pending[0]
    rid = _safe_name(_record_id(rec))
    path = rec.get("file")
    out = os.path.join(results_dir, rid + ".json")
    if not path or not os.path.exists(path):
        result = {"schema_version": 1, "tool": "geng-pro", "version": __version__,
                  "id": rid, "error": "file not found", "file": path,
                  "meta": rec, "file_band": "ERROR", "file_score_0_100": 0}
    else:
        result = scan_file(path, tier=args.tier)
        result["id"] = rid
        result["meta"] = rec  # paper metadata: title, doi, url -- paper-centric, no person
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({"status": "scanned", "id": rid, "band": result.get("file_band"),
                      "score": result.get("file_score_0_100"),
                      "remaining": len(pending) - 1, "out": out}, ensure_ascii=False))
    return 0


def cmd_queue_status(args):
    queue = args.queue or DEFAULT_QUEUE
    results_dir = args.results_dir or DEFAULT_RESULTS
    total = 0
    if os.path.exists(queue):
        with open(queue, encoding="utf-8") as f:
            total = sum(1 for line in f if line.strip())
    done = len(glob.glob(os.path.join(results_dir, "*.json")))
    print(json.dumps({"queue": queue, "total": total, "done": done,
                      "pending": max(0, total - done)}, ensure_ascii=False))
    return 0


def cmd_dashboard(args):
    from .dashboard import build_dashboard
    results_dir = args.results_dir or DEFAULT_RESULTS
    out = args.out or os.path.join(results_dir, "dashboard.html")
    n, flagged = build_dashboard(results_dir, out)
    print(json.dumps({"status": "built", "papers": n, "flagged": flagged, "out": out},
                     ensure_ascii=False))
    return 0


def cmd_paper_scan(args):
    import glob as _glob
    from .scan import scan_paper
    paths = []
    for a in args.paths:
        if os.path.isdir(a):
            paths += sorted(_glob.glob(os.path.join(a, "*.xlsx"))
                            + _glob.glob(os.path.join(a, "*.xlsm"))
                            + _glob.glob(os.path.join(a, "*.csv")))
        else:
            paths.append(a)
    res = scan_paper(paths, tier=args.tier)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    if args.json:
        # drop the heavy per-file reports unless --full
        slim = dict(res)
        if not args.full:
            slim["files"] = [{k: v for k, v in fr.items() if k != "report"} for fr in res["files"]]
        print(json.dumps(slim, ensure_ascii=False, indent=2))
    else:
        b = res["paper_band"]
        print("=" * 64)
        print("  geng-pro 论文级可疑度评分")
        print("=" * 64)
        print(f"  补充数据文件: {res['n_files']}  |  预警文件(橙/红): {res['flagged_files']}  |  强预警(红): {res['red_files']}")
        print(f"  累计触发检测项: {res['total_fired']}  |  异常类型: {res['anomaly_types']}")
        print()
        print(f"  >>> 论文整体可疑度: {b}  /  {res['paper_score_0_100']}/100 <<<")
        print("=" * 64)
        order = {"RED": 3, "ORANGE": 2, "YELLOW": 1, "GREEN": 0, "ERROR": -1}
        for fr in sorted(res["files"], key=lambda x: -order.get(x["band"], 0) * 1000 - x["score_0_100"]):
            print(f"  {fr['file']:<16}{fr['band']:<8}{fr['score_0_100']:<6}{fr.get('fired', [])}")
        print()
        print("  ⚠ " + res["disclaimer"])
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="geng-pro",
                                description="论文补充数据完整性筛查 (耿同学式). 仅出预警，非定论；只针对论文，不针对人。")
    p.add_argument("--version", action="version", version=f"geng-pro {__version__}")
    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("scan", help="扫描单个 xlsx/csv 文件")
    sp.add_argument("file")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--sheet", default=None)
    sp.add_argument("--tier", default="core", choices=["core", "extended", "all"])
    sp.add_argument("--out", default=None)
    sp.set_defaults(func=cmd_scan)

    tp = sub.add_parser("tests", help="列出检测电池组")
    tp.add_argument("--json", action="store_true")
    tp.set_defaults(func=cmd_tests)

    stp = sub.add_parser("selftest", help="合成数据自测 (脏 vs 干净)")
    stp.set_defaults(func=cmd_selftest)

    qn = sub.add_parser("queue-next", help="[Ralph Loop] 处理队列中下一篇 (幂等)")
    qn.add_argument("--queue", default=None)
    qn.add_argument("--results-dir", default=None)
    qn.add_argument("--tier", default="core")
    qn.set_defaults(func=cmd_queue_next)

    qs = sub.add_parser("queue-status", help="队列进度")
    qs.add_argument("--queue", default=None)
    qs.add_argument("--results-dir", default=None)
    qs.set_defaults(func=cmd_queue_status)

    ps = sub.add_parser("paper-scan", help="把一篇论文的全部补充数据聚成 ONE 可疑度分数")
    ps.add_argument("paths", nargs="+", help="补充数据文件或目录")
    ps.add_argument("--json", action="store_true")
    ps.add_argument("--full", action="store_true", help="JSON 含每文件完整报告")
    ps.add_argument("--tier", default="core", choices=["core", "extended", "all"])
    ps.add_argument("--out", default=None)
    ps.set_defaults(func=cmd_paper_scan)

    db = sub.add_parser("dashboard", help="生成只对论文的 dashboard")
    db.add_argument("--results-dir", default=None)
    db.add_argument("--out", default=None)
    db.set_defaults(func=cmd_dashboard)

    args = p.parse_args(argv)
    if not getattr(args, "cmd", None):
        p.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
