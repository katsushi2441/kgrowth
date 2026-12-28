#!/usr/bin/env python3
"""コンテンツの種類ごとに、Google に使われているか（インデックス・検索での表示）を測る。

1. robots.txt のサイトマップから全 URL を集め、ホスト＋パスの先頭で種類に分ける
2. Search Console の過去90日の「表示のあったページ」と突き合わせる（表示あり＝インデックスされて検索に出た）
3. 種類ごとに数本、URL 検査 API で Google の判定（coverageState）を見る

出力: kgrowth/outputs/index_coverage_YYYYMMDD.tsv と inspect_YYYYMMDD.tsv
使い方: /usr/bin/python3 scripts/index_coverage.py [--inspect 4]
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import gzip
import html
import json
import os
import random
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kgrowth.gsc import fetch_all, get_gcloud_access_token  # noqa: E402

QP = "dogwood-wharf-469003-n1"
HOSTS = {
    "kurage.exbridge.jp": "https://kurage.exbridge.jp/",
    "exbridge.jp": "https://exbridge.jp/",
    "www.exdirect.net": "https://www.exdirect.net/",
    "xb4g.com": "https://xb4g.com/",
    "kappstore.exbridge.jp": "https://kappstore.exbridge.jp/",
    "proto.exbridge.jp": "https://proto.exbridge.jp/",
}
UA = "Mozilla/5.0 (compatible; exbridge-index-coverage/1.0)"
OUT = ROOT / "outputs"


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=120) as r:
        b = r.read()
    if b[:2] == b"\x1f\x8b":
        b = gzip.decompress(b)
    return b


def sitemap_urls(host: str) -> list[str]:
    try:
        robots = get(f"https://{host}/robots.txt").decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        robots = ""
    todo = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots) or [f"https://{host}/sitemap.xml"]
    seen, urls = set(), []
    while todo:
        sm = todo.pop()
        if sm in seen:
            continue
        seen.add(sm)
        try:
            x = get(sm).decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            print(f"  ! {sm}: {e}", file=sys.stderr)
            continue
        locs = [html.unescape(u).strip() for u in re.findall(r"<loc>\s*(.*?)\s*</loc>", x, re.S)]
        if "<sitemapindex" in x:
            todo.extend(locs)
        else:
            urls.extend(u for u in locs if urllib.parse.urlparse(u).hostname == host)
    return list(dict.fromkeys(urls))


def group_of(url: str) -> str:
    p = urllib.parse.urlparse(url)
    parts = [x for x in p.path.split("/") if x]
    if not parts:
        return f"{p.hostname} /"
    first = parts[0]
    if first.endswith((".html", ".htm")) and len(parts) == 1:
        return f"{p.hostname} /*.html"
    g = "/" + first
    # 2段目まで見ると性質が分かれるもの
    if first in ("giin", "mind", "guide", "agent", "oss", "busshitsu", "hinmei", "vuln") and len(parts) > 1:
        sec = parts[1]
        if not re.search(r"\d{3,}|\.html$", sec) and len(parts) > 2:
            g += "/" + sec
    if first.endswith(".php") and p.query:
        k = p.query.split("=")[0]
        g += f"?{k}="
    elif first.endswith(".php") and len(parts) > 1:
        g += "/" + (parts[1] if not re.search(r"\d", parts[1]) else "…")
    return f"{p.hostname} {g}"


def norm(u: str) -> str:
    u = u.split("#")[0]
    return u


def inspect(token: str, site: str, url: str) -> dict:
    req = urllib.request.Request(
        "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
        data=json.dumps({"inspectionUrl": url, "siteUrl": site, "languageCode": "ja"}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "X-Goog-User-Project": QP},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            j = json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code} {e.read()[:200]!r}"}
    ir = j.get("inspectionResult", {}).get("indexStatusResult", {})
    return {
        "verdict": ir.get("verdict", ""),
        "coverage": ir.get("coverageState", ""),
        "lastCrawl": (ir.get("lastCrawlTime") or "")[:10],
        "canonical": ir.get("googleCanonical", ""),
        "robots": ir.get("robotsTxtState", ""),
        "indexing": ir.get("indexingState", ""),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inspect", type=int, default=4, help="種類ごとに URL 検査する本数（0 で検査しない）")
    ap.add_argument("--days", type=int, default=90)
    a = ap.parse_args()
    os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
    token = get_gcloud_access_token()
    end = (dt.date.today() - dt.timedelta(days=3)).isoformat()
    start = (dt.date.today() - dt.timedelta(days=3 + a.days)).isoformat()
    today = dt.date.today().strftime("%Y%m%d")
    OUT.mkdir(exist_ok=True)

    sm_by_group: dict[str, list[str]] = collections.defaultdict(list)
    shown: dict[str, tuple[int, int]] = {}
    for host, site in HOSTS.items():
        urls = sitemap_urls(host)
        print(f"{host}: サイトマップ {len(urls):,} URL", file=sys.stderr)
        for u in urls:
            sm_by_group[group_of(u)].append(u)
        try:
            rows = fetch_all(token, site, ["page"], start, end, 25000, QP)
        except Exception as e:  # noqa: BLE001
            print(f"  ! GSC {host}: {e}", file=sys.stderr)
            rows = []
        print(f"  GSC 表示のあったページ {len(rows):,}", file=sys.stderr)
        for r in rows:
            u = norm(r["keys"][0])
            c, i = shown.get(u, (0, 0))
            shown[u] = (c + int(r["clicks"]), i + int(r["impressions"]))

    # 表示はあるがサイトマップに無い URL も種類ごとに数える
    in_sm = {u for us in sm_by_group.values() for u in us}
    extra = collections.Counter(group_of(u) for u in shown if u not in in_sm)

    lines = ["種類\tサイトマップのURL\t検索に出たURL\t割合\tクリック\t表示\tサイトマップ外で検索に出たURL"]
    res = []
    for g, us in sm_by_group.items():
        hit = [u for u in us if u in shown]
        c = sum(shown[u][0] for u in hit)
        i = sum(shown[u][1] for u in hit)
        res.append((g, len(us), len(hit), c, i, extra.get(g, 0)))
    for g, n in extra.items():
        if g not in sm_by_group:
            us = [u for u in shown if u not in in_sm and group_of(u) == g]
            res.append((g, 0, 0, sum(shown[u][0] for u in us), sum(shown[u][1] for u in us), n))
    res.sort(key=lambda x: -x[1])
    for g, n, h, c, i, ex in res:
        lines.append(f"{g}\t{n}\t{h}\t{(h / n * 100 if n else 0):.1f}%\t{c}\t{i}\t{ex}")
    p = OUT / f"index_coverage_{today}.tsv"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(p)

    if a.inspect:
        random.seed(1228)
        il = ["種類\tURL\t判定\t状態\t最終クロール\tGoogle の canonical"]
        for g, n, h, c, i, ex in res:
            if n < 5:
                continue
            host = g.split(" ")[0]
            site = HOSTS[host]
            never = [u for u in sm_by_group[g] if u not in shown]
            for u in random.sample(never, min(a.inspect, len(never))):
                r = inspect(token, site, u)
                if "HTTP 401" in r.get("error", ""):  # トークンは1時間で切れる。取り直して1回だけやり直す
                    token = get_gcloud_access_token()
                    r = inspect(token, site, u)
                il.append(f"{g}\t{u}\t{r.get('verdict', '')}\t{r.get('coverage', r.get('error', ''))}\t{r.get('lastCrawl', '')}\t{r.get('canonical', '')}")
        q = OUT / f"inspect_{today}.tsv"
        q.write_text("\n".join(il) + "\n", encoding="utf-8")
        print(q)


if __name__ == "__main__":
    main()
