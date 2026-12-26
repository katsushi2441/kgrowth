#!/usr/bin/env python3
"""自社4サイトの Search Console（90日・ページ別と ページ×語）を落とす（読み取りのみ）。OSS 別の集計は oss_demand_report.py。
  /usr/bin/python3 kgrowth/scripts/oss_demand.py [days=90]"""
import json, sys, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
W = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(W / "googleads"))
from gsc_oauth import access_token
SITES = {"kurage": "https://kurage.exbridge.jp/", "exbridge": "https://exbridge.jp/", "kappstore": "https://kappstore.exbridge.jp/", "exdirect": "https://www.exdirect.net/"}
days = int(sys.argv[1]) if len(sys.argv) > 1 else 90
tok = access_token()
def q(a):
    n, s, dims, typ = a; rows = []
    while True:
        b = {"startDate": str(date.today() - timedelta(days=days)), "endDate": str(date.today()), "dimensions": dims, "rowLimit": 25000, "startRow": len(rows), "type": typ}
        r = urllib.request.Request(f"https://www.googleapis.com/webmasters/v3/sites/{urllib.parse.quote(s, safe='')}/searchAnalytics/query", data=json.dumps(b).encode(), headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
        try: x = json.load(urllib.request.urlopen(r, timeout=120)).get("rows", [])
        except urllib.error.HTTPError as e: return n, dims, typ, f"HTTP {e.code} {e.read()[:200]}"
        rows += x
        if len(x) < 25000: return n, dims, typ, rows
jobs = [(n, s, d, t) for n, s in SITES.items() for d, t in ((["page"], "web"), (["page"], "video"), (["page", "query"], "web"))]
(W / f"kgrowth/outputs/oss_demand_{date.today():%Y%m%d}").mkdir(parents=True, exist_ok=True)
out = {"days": days, "end": str(date.today()), "rows": []}
for n, dims, typ, rows in ThreadPoolExecutor(6).map(q, jobs):
    if isinstance(rows, str): print(n, dims, typ, rows); continue
    print(n, "+".join(dims), typ, len(rows), "行 クリック", sum(r["clicks"] for r in rows), "表示", sum(r["impressions"] for r in rows))
    out["rows"].append({"site": n, "dims": dims, "type": typ, "rows": [[*r["keys"], r["clicks"], r["impressions"], round(r["position"], 1)] for r in rows]})
(W / f"kgrowth/outputs/oss_demand_{date.today():%Y%m%d}/gsc.json").write_text(json.dumps(out, ensure_ascii=False))
