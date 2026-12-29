#!/usr/bin/env python3
"""ページのまとまり（パス）ごとに、来た人・検索の言葉・流入元を並べる（2026-12-29）。

  /usr/bin/python3 kgrowth/scripts/path_visitors.py --host www.exdirect.net --path /mind/ --path /business/ [--days 28]

- 来た人と流入元: simpletrack（UA でボットを除く・訪問者ハッシュで数える・その日最初に着いたページの参照元を経路にする）
- 本当に来た人（操作あり・日本）: 人の判定の記録（2026-12-28 夜から）
- 検索の言葉: Search Console（4日前まで。URL のプロパティ https://<host>/ をページで絞る）
- GA4: 参考（ボットが混ざる）
集計の部品は kgrowth/visitors_daily.py のものを使う（判定をそろえるため）。
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kgrowth import gsc  # noqa: E402
from kgrowth import visitors_daily as vd  # noqa: E402


def _path_of(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).path or "/"
    except ValueError:
        return ""


def simpletrack(host: str, prefix: str, days: list[str]) -> dict:
    """訪問者ごとに、その日このパスに最初に着いたときの参照元を経路にする。"""
    per_day = collections.Counter()
    src = collections.Counter()
    land = collections.Counter()
    pages = collections.Counter()
    seen_all = set()
    for mon in sorted({d[:7] for d in days}):
        p = vd.ST_DIR / host / f"access-{mon}.log"
        if not p.exists():
            continue
        first = {}
        with open(p, encoding="utf-8", errors="ignore") as fh:
            for ln in fh:
                day = ln[:10]
                if day not in days:
                    continue
                f = [x.strip() for x in ln.split("|")]
                if len(f) < 5:
                    continue
                _t, vid, url, ref, ua = f[:5]
                if not ua or vd.NOT_HUMAN.search(ua):
                    continue
                path = _path_of(url)
                if not path.startswith(prefix):
                    continue
                pages[(path, vid)] += 1
                key = (day, vid)
                if key not in first:
                    first[key] = (vd._source_of(ref, url, host), path)
        for (day, vid), (s, path) in first.items():
            per_day[day] += 1
            src[s] += 1
            land[path] += 1
            seen_all.add(vid)
    page_people = collections.Counter()
    for (path, _vid) in pages:
        page_people[path] += 1
    return {"per_day": per_day, "src": src, "land": land, "people": len(seen_all), "visits": sum(per_day.values()), "pages": page_people}


def human(host: str, prefix: str, days: list[str]) -> dict:
    out = {"jp_e": collections.Counter(), "src": collections.Counter(), "all": 0}
    for mon in sorted({d[:7] for d in days}):
        for p in sorted((vd.ST_DIR / "human").glob(f"{host}/human-{mon}-*.log")):
            v = {}
            with open(p, encoding="utf-8", errors="ignore") as fh:
                for ln in fh:
                    day = ln[:10]
                    if day not in days:
                        continue
                    f = [x.strip() for x in ln.split("|")]
                    if len(f) < 10:
                        continue
                    _t, vid, k, tz, _lang, wd, _sw, url, ref, ua = f[:10]
                    if wd == "1" or not ua or vd.NOT_HUMAN.search(ua) or not _path_of(url).startswith(prefix):
                        continue
                    d = v.setdefault((day, vid), {"jp": tz == "Asia/Tokyo", "e": False, "src": None})
                    if k == "v" and d["src"] is None:
                        d["src"] = vd._source_of(ref, url, host)
                    if k == "e":
                        d["e"] = True
            for (day, _vid), d in v.items():
                out["all"] += 1
                if d["e"] and d["jp"]:
                    out["jp_e"][day] += 1
                    out["src"][d["src"] or "不明"] += 1
    return out


def gsc_rows(host: str, prefix: str, start: str, end: str, dim: str) -> list[dict]:
    saved = os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
    try:
        t = gsc.get_gcloud_access_token()
    finally:
        if saved is not None:
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = saved
    body = {"startDate": start, "endDate": end, "dimensions": [dim], "rowLimit": 50,
            "dimensionFilterGroups": [{"filters": [{"dimension": "page", "operator": "contains", "expression": f"//{host}{prefix}"}]}]}
    return gsc.query_search_analytics(t, f"https://{host}/", body, vd.GSC_PROJECT)


def ga4(host: str, prefix: str, start: str, end: str) -> list:
    c, T = vd._ga4()
    flt = T.FilterExpression(and_group=T.FilterExpressionList(expressions=[
        T.FilterExpression(filter=T.Filter(field_name="hostName", string_filter=T.Filter.StringFilter(value=host))),
        T.FilterExpression(filter=T.Filter(field_name="pagePath", string_filter=T.Filter.StringFilter(
            value=prefix, match_type=T.Filter.StringFilter.MatchType.BEGINS_WITH)))]))
    r = c.run_report(T.RunReportRequest(property=vd.GA4_PROPERTY, date_ranges=[T.DateRange(start_date=start, end_date=end)],
                     dimensions=[T.Dimension(name="sessionSource"), T.Dimension(name="sessionMedium")],
                     metrics=[T.Metric(name="activeUsers"), T.Metric(name="engagedSessions")], dimension_filter=flt, limit=30))
    return sorted(([v.value for v in x.dimension_values], [int(float(v.value)) for v in x.metric_values]) for x in r.rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="www.exdirect.net")
    ap.add_argument("--path", action="append", required=True)
    ap.add_argument("--days", type=int, default=28)
    ap.add_argument("--no-sync", action="store_true")
    a = ap.parse_args()
    today = dt.datetime.now(vd.JST).date()
    days = [(today - dt.timedelta(days=i)).isoformat() for i in range(a.days - 1, -1, -1)]
    if not a.no_sync:
        months = sorted({d[:7] for d in days})
        vd._sync_simpletrack(months)
        vd._sync_human(months)
    gend = (today - dt.timedelta(days=vd.GSC_LAG_DAYS)).isoformat()
    gstart = (today - dt.timedelta(days=vd.GSC_LAG_DAYS + a.days - 1)).isoformat()
    for prefix in a.path:
        print(f"\n===== https://{a.host}{prefix}  （{days[0]}〜{days[-1]}）=====")
        st = simpletrack(a.host, prefix, days)
        print(f"[来た人・simpletrack] 人 {st['people']}／訪問（人×日）{st['visits']}")
        print("  日ごと: " + " ".join(f"{d[5:]}:{st['per_day'][d]}" for d in days if st['per_day'][d]))
        print("  流入元: " + "、".join(f"{k} {n}" for k, n in st["src"].most_common(12)))
        print("  よく見られたページ（人）: " + "、".join(f"{k} {n}" for k, n in st["pages"].most_common(10)))
        hu = human(a.host, prefix, days)
        print(f"[本当に来た人・操作あり日本・12/28夜から] {sum(hu['jp_e'].values())}（開いた {hu['all']}）"
              + (" 流入元: " + "、".join(f"{k} {n}" for k, n in hu["src"].most_common(8)) if hu["src"] else ""))
        try:
            q = gsc_rows(a.host, prefix, gstart, gend, "query")
            pg = gsc_rows(a.host, prefix, gstart, gend, "page")
            print(f"[Search Console {gstart}〜{gend}] クリック {sum(r['clicks'] for r in pg):.0f}／表示 {sum(r['impressions'] for r in pg):.0f}")
            for r in sorted(q, key=lambda r: (-r["clicks"], -r["impressions"]))[:25]:
                print(f"  {r['keys'][0]}　クリック{r['clicks']:.0f} 表示{r['impressions']:.0f} 順位{r['position']:.1f}")
            print("  ページ: " + "、".join(f"{r['keys'][0].split(a.host)[-1]} {r['clicks']:.0f}/{r['impressions']:.0f}" for r in sorted(pg, key=lambda r: -r["impressions"])[:10]))
        except Exception as e:  # noqa: BLE001
            print(f"[Search Console] 取れませんでした（{str(e)[:120]}）")
        try:
            print("[GA4・参考] " + "、".join(f"{s}/{m} {u}人(操作{e})" for (s, m), (u, e) in sorted(ga4(a.host, prefix, days[0], days[-1]), key=lambda r: -r[1][0])[:12]))
        except Exception as e:  # noqa: BLE001
            print(f"[GA4] 取れませんでした（{str(e)[:120]}）")


if __name__ == "__main__":
    main()
