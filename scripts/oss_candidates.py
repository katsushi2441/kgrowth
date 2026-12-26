#!/usr/bin/env python3
"""キットも書籍も無い OSS を、検索のクリック順に出す（oss_demand.py → oss_demand_report.py のあとに動かす）。30日ごとの推移は Search Console を引く。
  /usr/bin/python3 kgrowth/scripts/oss_candidates.py [件数=25]"""
import json, re, sys, collections, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
W = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(W / "googleads"))
from gsc_oauth import access_token
O = sorted((W / "kgrowth/outputs").glob("oss_demand_*"))[-1]; N = int(sys.argv[1]) if len(sys.argv) > 1 else 25
books = {f.stem: f.read_text() for f in (W / "kmind/mind/inc/books").glob("*.json")}
titles = " ".join(str(json.loads(t).get("title", "")) for t in books.values()).lower()
kits = set(re.findall(r"^  '?([\w.-]+)'?: \{ id:", (W / "kpayload/scripts/kapp-kits.ts").read_text(), re.M))
apps = (W / "kmind/mind/inc/kapp_apps.json").read_text().lower()
cat = {x["slug"]: x for f in ("oss-catalog-harvested", "oss-catalog") for x in json.load(open(W / f"kpayload/data/{f}.json"))}
q = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
for b in json.load(open(O / "gsc.json"))["rows"]:
    if b["dims"] != ["page", "query"]: continue
    for u, k, c, i, p in b["rows"]:
        m = re.search(r"/(?:oss|ai-system)/([^/?#]+)", u)
        if m: z = q[m[1]][k]; z[0] += c; z[1] += i
word = lambda n, t: re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", t)
rows = []
for s, n, c, i, p in json.load(open(O / "oss.json")):
    if s in cat and not (s in kits or s in books or word(n.lower(), apps) or word(n.lower(), titles)): rows.append((s, n, c, i, p))
tok = access_token()
def trend(a):
    s, pages = a; out = []
    for k in (2, 1, 0):
        t = 0
        for site in ("https://kurage.exbridge.jp/", "https://exbridge.jp/"):
            b = {"startDate": str(date.today() - timedelta(days=30 * k + 32)), "endDate": str(date.today() - timedelta(days=30 * k + 3)), "dimensions": ["page"], "rowLimit": 1000,
                 "dimensionFilterGroups": [{"filters": [{"dimension": "page", "operator": "includingRegex", "expression": f"/(oss|ai-system)/{re.escape(s)}/"}]}]}
            r = urllib.request.Request(f"https://www.googleapis.com/webmasters/v3/sites/{urllib.parse.quote(site, safe='')}/searchAnalytics/query", data=json.dumps(b).encode(), headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
            t += sum(x["clicks"] for x in json.load(urllib.request.urlopen(r, timeout=60)).get("rows", []))
        out.append(t)
    return out
for (s, n, c, i, p), t in zip(rows[:N], ThreadPoolExecutor(6).map(trend, [(r[0], r[4]) for r in rows[:N]])):
    qs = sorted(q[s].items(), key=lambda x: (-x[1][0], -x[1][1]))[:5]
    x = cat[s]; print(c, i, s, "→".join(map(str, t)), "|", x.get("license"), "|", (x.get("japaneseStatus") or "")[:30], "|", (x.get("summary") or "")[:36], "|", [f"{a}:{b[0]}/{b[1]}" for a, b in qs], p[:2])
