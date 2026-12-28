#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""来た人の日報（2026-12-28）。経路ごとに、いちばん確かな数え方で「本当に来た人」を出し、毎朝メールで送る。

- GA4（全サイト共通 G-BP0650KDFR）の合計は、中国などからの巡回プログラムが9割以上で役に立たない。
  人の数は「日本」と「検索・AI・SNS から来た分」で見る。
- Google 検索は Search Console のクリック数がいちばん確か（ボットは入らない）。数が出そろうのに日がかかるので、
  **4日前の日**の数を出す。同じ日の GA4 の Google 検索からの訪問と並べ、GA4 がどれだけ取れているかも出す。
- X は、アプリの中のブラウザで参照元が落ちて GA4 では「直接」に紛れる。simpletrack は URL を # まで残すので、
  当社が貼る `#ref=x-…` と、参照元 t.co / x.com を simpletrack から数える。
- ChatGPT などの AI は、回答のリンクを押した人だけが数えられる（GA4 の参照元と simpletrack の参照元）。

simpletrack の記録（heteml の各サイトの access-YYYY-MM.log・行は「日時 | 訪問者 | URL | 参照元 | UA」）は、
増えた分だけを FTP で取り、/mnt/data/kgrowth_simpletrack/ に足していく（kurage は月2GBあるので丸ごとは取らない）。
宛先は aixec/.env の KGROWTH_REPORT_TO（無ければ KMIND_XREPLY_MAIL_TO）。

  /usr/bin/python3 -m kgrowth.visitors_daily [--day YYYY-MM-DD] [--no-mail]
  kdeck ゴール kgrowth-visitors-daily（毎朝7時以降に1回）は report_job を呼ぶ
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import ftplib
import json
import os
import re
import smtplib
import ssl
import sys
import urllib.parse
from email.mime.text import MIMEText
from pathlib import Path

JST = dt.timezone(dt.timedelta(hours=9))
ENV = "/home/kojima/work/aixec/.env"
GA4_PROPERTY = "properties/514635410"
GA4_KEY = os.path.expanduser("~/.config/kurage-ga4-sa.json")
GSC_PROJECT = "dogwood-wharf-469003-n1"
GSC_LAG_DAYS = 4
ST_DIR = Path("/mnt/data/kgrowth_simpletrack")
REPORT_DIR = Path(__file__).resolve().parent.parent / "reports" / "visitors"
# simpletrack の記録がある所（サイト名 → heteml のフォルダ）
ST_SITES = {
    "kurage.exbridge.jp": "/web/kurage_exbridge_jp",
    "exbridge.jp": "/web/exbridge_jp",
    "www.exdirect.net": "/web/exbridge_jp/exdirect",
    "xb4g.com": "/web/xb4g_com",
    "kappstore.exbridge.jp": "/web/kappstore_exbridge_jp",
}
FIRST_FETCH_BYTES = 300_000_000  # 初回は月のファイルの終わりからこれだけ取る（kurage で約3日分）
# Search Console（URL のプロパティ）
GSC_SITES = ["https://kurage.exbridge.jp/", "https://exbridge.jp/", "https://www.exdirect.net/", "https://xb4g.com/",
             "https://kappstore.exbridge.jp/", "https://aixec.exbridge.jp/", "https://proto.exbridge.jp/"]
# 人でない UA（kmind/scripts/mind_access.py と同じ考え方。Nexus 5X Build/MMB29P は Googlebot のスマホ版）
NOT_HUMAN = re.compile(r"bot|crawl|spider|GoogleOther|Google-|Slurp|facebookexternal|AIxEC|OGP Preview|python-requests|curl/|Wget|"
                       r"Go-http|okhttp|libwww|Java/|HeadlessChrome|PhantomJS|Playwright|Puppeteer|exbridge|Nexus 5X Build/MMB29P", re.I)
AI_REF = {"chatgpt.com": "ChatGPT", "chat.openai.com": "ChatGPT", "gemini.google.com": "Gemini", "perplexity.ai": "Perplexity",
          "claude.ai": "Claude", "copilot.microsoft.com": "Copilot"}
X_REF = ("t.co", "x.com", "twitter.com", "mobile.twitter.com")


def _env() -> dict:
    e = {}
    for line in open(ENV, encoding="utf-8"):
        m = re.match(r"([A-Z0-9_]+)=(.*)", line.strip())
        if m:
            e[m.group(1)] = m.group(2).strip('"\'')
    return e


# ---------- simpletrack ----------
def _sync_simpletrack(months: list[str]) -> dict:
    """月のファイルの増えた分だけを取って足す。戻り値は取ったバイト数。"""
    e = _env()
    ST_DIR.mkdir(parents=True, exist_ok=True)
    state_p = ST_DIR / "state.json"
    state = json.loads(state_p.read_text()) if state_p.exists() else {}
    got = {}
    f = ftplib.FTP(e["FTP_HOST"], timeout=120)
    f.login(e["FTP_USER"], e["FTP_PASS"])
    try:
        for host, d in ST_SITES.items():
            for mon in months:
                remote = f"{d}/access-{mon}.log"
                f.voidcmd("TYPE I")
                try:
                    size = f.size(remote)
                except ftplib.error_perm:
                    continue
                local = ST_DIR / host / f"access-{mon}.log"
                local.parent.mkdir(parents=True, exist_ok=True)
                off = state.get(remote)
                if off is None or not local.exists():
                    off = max(0, size - FIRST_FETCH_BYTES)
                    local.write_bytes(b"")
                if size < off:  # 作り直された
                    off = 0
                    local.write_bytes(b"")
                if size > off:
                    with open(local, "ab") as out:
                        f.retrbinary(f"RETR {remote}", out.write, rest=off)
                got[remote] = size - off
                state[remote] = size
    finally:
        try:
            f.quit()
        except Exception:  # noqa: BLE001
            pass
    state_p.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    return got


def _ref_host(ref: str) -> str:
    try:
        return (urllib.parse.urlparse(ref).hostname or "").lower()
    except ValueError:
        return ""


def _simpletrack_day(day: str) -> dict:
    """その日の人の分（UA でボットを除く）を、X・AI で数える。"""
    mon = day[:7]
    out = {"people": collections.Counter(), "x": collections.defaultdict(set), "x_tags": collections.defaultdict(set),
           "ai": collections.defaultdict(set)}
    for host in ST_SITES:
        p = ST_DIR / host / f"access-{mon}.log"
        if not p.exists():
            continue
        seen = set()
        with open(p, encoding="utf-8", errors="ignore") as fh:
            for ln in fh:
                if not ln.startswith(day):
                    continue
                f = [x.strip() for x in ln.split("|")]
                if len(f) < 5:
                    continue
                _t, vid, url, ref, ua = f[:5]
                if not ua or NOT_HUMAN.search(ua):
                    continue
                seen.add(vid)
                rh = _ref_host(ref)
                try:
                    frag = urllib.parse.urlparse(url).fragment
                except ValueError:
                    frag = ""
                m = re.search(r"(?:^|&)ref=(x-[^&]+)", frag)
                if m:
                    out["x_tags"][m.group(1)].add(vid)
                if m or rh in X_REF:
                    out["x"][host].add(vid)
                for k, name in AI_REF.items():
                    if rh == k or rh.endswith("." + k) or f"utm_source={k}" in url:
                        out["ai"][name].add(vid)
                        break
        out["people"][host] = len(seen)
    return out


# ---------- 人の判定（st_hit・2026-12-28 夜から） ----------
HUMAN_REMOTE = "/exb_tags/data"  # heteml の公開フォルダの外。<ホスト>/human-YYYY-MM-<uid>.log


def _sync_human(months: list[str]) -> dict:
    """人の判定の記録を、増えた分だけ取る。"""
    e = _env()
    base = ST_DIR / "human"
    base.mkdir(parents=True, exist_ok=True)
    state_p = base / "state.json"
    state = json.loads(state_p.read_text()) if state_p.exists() else {}
    got = {}
    f = ftplib.FTP(e["FTP_HOST"], timeout=120)
    f.login(e["FTP_USER"], e["FTP_PASS"])
    f.encoding = "utf-8"
    try:
        hosts = [x.rsplit("/", 1)[-1] for x in f.nlst(HUMAN_REMOTE)]
        for host in hosts:
            if host.startswith("."):
                continue
            try:
                names = [x.rsplit("/", 1)[-1] for x in f.nlst(f"{HUMAN_REMOTE}/{host}")]
            except ftplib.error_perm:
                continue
            for name in names:
                if not any(name.startswith(f"human-{m}-") for m in months):
                    continue
                remote = f"{HUMAN_REMOTE}/{host}/{name}"
                f.voidcmd("TYPE I")
                size = f.size(remote)
                local = base / host / name
                local.parent.mkdir(parents=True, exist_ok=True)
                off = state.get(remote, 0) if local.exists() else 0
                if size < off:
                    off = 0
                if off == 0:
                    local.write_bytes(b"")
                if size > off:
                    with open(local, "ab") as out:
                        f.retrbinary(f"RETR {remote}", out.write, rest=off)
                got[remote] = size - off
                state[remote] = size
    finally:
        try:
            f.quit()
        except Exception:  # noqa: BLE001
            pass
    state_p.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    return got


def _source_of(ref: str, url: str, host: str) -> str:
    """最初に着いたときの参照元を、経路の名前にする。"""
    rh = _ref_host(ref)
    try:
        frag = urllib.parse.urlparse(url).fragment
    except ValueError:
        frag = ""
    if re.search(r"(?:^|&)ref=x-", frag) or rh in X_REF:
        return "X"
    for k, name in AI_REF.items():
        if rh == k or rh.endswith("." + k) or f"utm_source={k}" in url:
            return name
    if re.match(r"(www\.)?google\.", rh):
        return "Google 検索"
    if "yahoo" in rh:
        return "Yahoo"
    if "bing.com" in rh:
        return "Bing"
    if "duckduckgo" in rh:
        return "DuckDuckGo"
    if not rh:
        return "直接（ブックマーク・アプリ内など）"
    if re.search(r"(^|\.)(exbridge\.jp|exdirect\.net|xb4g\.com)$", rh) or rh == "katsushi2441.github.io":
        return "当社のほかのサイト・サイト内"
    return "ほかのサイト（" + rh + "）"


def _human_day(day: str) -> dict:
    """その日の、操作のあった人（自動操作の印なし・UA が人）を、サイト・国・経路で数える。
    訪問者ごとに、その日最初の「表示」の参照元を経路とする。"""
    mon = day[:7]
    base = ST_DIR / "human"
    v = {}  # (host, vid) -> dict
    for p in sorted(base.glob(f"*/human-{mon}-*.log")):
        host = p.parent.name
        with open(p, encoding="utf-8", errors="ignore") as fh:
            for ln in fh:
                if not ln.startswith(day):
                    continue
                f = [x.strip() for x in ln.split("|")]
                if len(f) < 10:
                    continue
                t, vid, k, tz, lang, wd, sw, url, ref, ua = f[:10]
                if wd == "1" or not ua or NOT_HUMAN.search(ua):
                    continue
                d = v.setdefault((host, vid), {"jp": tz == "Asia/Tokyo", "e": False, "src": None, "tags": set()})
                if k == "v" and d["src"] is None:
                    d["src"] = _source_of(ref, url, host)
                if k == "e":
                    d["e"] = True
                try:
                    m = re.search(r"(?:^|&)ref=(x-[^&]+)", urllib.parse.urlparse(url).fragment)
                except ValueError:
                    m = None
                if m:
                    d["tags"].add(m.group(1))
    out = {"sites": collections.defaultdict(lambda: [0, 0, 0]), "src": collections.Counter(), "src_site": collections.defaultdict(collections.Counter),
           "x_tags": collections.Counter(), "any": bool(v)}
    for (host, _vid), d in v.items():
        s = out["sites"][host]
        s[2] += 1                 # 開いた（操作なしも含む）
        if d["e"]:
            if d["jp"]:
                s[0] += 1         # 操作あり・日本
                src = d["src"] or "不明"
                out["src"][src] += 1
                out["src_site"][src][host] += 1
                for tg in d["tags"]:
                    out["x_tags"][tg] += 1
            else:
                s[1] += 1         # 操作あり・海外
    return out


# ---------- GA4 ----------
def _ga4():
    # 鍵は環境変数に入れない（入れると Search Console の gcloud の認証まで GA4 の鍵に変わり 403 になる）
    import warnings
    warnings.filterwarnings("ignore")
    from google.analytics.data_v1beta import BetaAnalyticsDataClient
    from google.analytics.data_v1beta import types as T
    return BetaAnalyticsDataClient.from_service_account_file(GA4_KEY), T


def _ga_rows(c, T, day, dims, mets, flt=None, limit=200):
    r = c.run_report(T.RunReportRequest(property=GA4_PROPERTY, date_ranges=[T.DateRange(start_date=day, end_date=day)],
                     dimensions=[T.Dimension(name=d) for d in dims], metrics=[T.Metric(name=m) for m in mets],
                     dimension_filter=flt, limit=limit))
    return [([v.value for v in x.dimension_values], [int(float(v.value)) for v in x.metric_values]) for x in r.rows]


def _ga_day(day: str) -> dict:
    c, T = _ga4()
    jp = T.FilterExpression(filter=T.Filter(field_name="country", string_filter=T.Filter.StringFilter(value="Japan")))
    total = _ga_rows(c, T, day, [], ["activeUsers"])
    japan = _ga_rows(c, T, day, [], ["activeUsers", "engagedSessions", "screenPageViews", "keyEvents"], jp)
    by_host = _ga_rows(c, T, day, ["hostName"], ["activeUsers"], jp, 30)
    src = _ga_rows(c, T, day, ["sessionSource", "sessionMedium"], ["activeUsers", "engagedSessions", "keyEvents"], None, 300)
    return {"total": total[0][1][0] if total else 0, "japan": japan[0][1] if japan else [0, 0, 0, 0],
            "by_host": sorted(by_host, key=lambda r: -r[1][0]), "src": src}


def _ga_google_by_host(day: str) -> dict:
    c, T = _ga4()
    rows = _ga_rows(c, T, day, ["hostName", "sessionSource", "sessionMedium"], ["sessions"], None, 500)
    out = collections.Counter()
    for (h, s, m), (n,) in rows:
        if s == "google" and m == "organic":
            out[h] += n
    return out


# ---------- Search Console ----------
def _gsc_day(day: str) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from kgrowth import gsc
    saved = os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)  # gcloud の利用者の認証で読む
    try:
        t = gsc.get_gcloud_access_token()
    finally:
        if saved is not None:
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = saved
    out = {}
    for s in GSC_SITES:
        try:
            rows = gsc.fetch_all(t, s, ["date"], day, day, 10, GSC_PROJECT)
            out[s] = (int(rows[0]["clicks"]), int(rows[0]["impressions"])) if rows else None
        except Exception as e:  # noqa: BLE001
            out[s] = f"取れませんでした（{str(e)[:60]}）"
    return out


# ---------- 日報 ----------
def build(day: str, gday: str) -> str:
    ga = _ga_day(day)
    st = _simpletrack_day(day)
    gsc = _gsc_day(gday)
    ga_g = _ga_google_by_host(gday)
    hu = _human_day(day)

    def src_sum(pred):
        u = e = k = 0
        for (s, m), (a, b, c) in ga["src"]:
            if pred(s, m):
                u += a; e += b; k += c
        return u, e, k

    L = []
    jp = ga["japan"]
    L.append(f"来た人の日報　{day}（Google 検索だけ {gday}）")
    L.append("")
    L.append(f"■ 本当に来た人（{day}・ページで操作があった人だけ）")
    if not hu["any"]:
        L.append("  この日の記録はありません（人の判定は 2026-12-28 の夜から全サイトで始めました）")
    else:
        L.append("  スクロール・タップ・キー入力・10秒以上の表示のどれかがあった人。自動操作のブラウザとボットの UA は外す。")
        L.append("  日本＝ブラウザのタイムゾーンが日本。人数は1日のうちの同じ人を1人と数える（サイトごと）。")
        tj = sum(x[0] for x in hu["sites"].values()); to = sum(x[1] for x in hu["sites"].values())
        L.append(f"  合計 日本 {tj:,}人・海外 {to:,}人")
        for h, (j, o, opened) in sorted(hu["sites"].items(), key=lambda kv: -kv[1][0]):
            L.append(f"    日本 {j:>5,}人・海外 {o:>4,}人（開いただけも含めると {opened:,}）  {h}")
        L.append("  どこから来たか（日本・操作のあった人）")
        for src, n in hu["src"].most_common():
            sites = "・".join(f"{hh} {nn}" for hh, nn in hu["src_site"][src].most_common(4))
            L.append(f"    {n:>5,}人  {src}（{sites}）")
        if hu["x_tags"]:
            L.append("  X のポストごと（#ref）")
            for tg, n in hu["x_tags"].most_common(15):
                L.append(f"    {n:>5,}人  {tg}")
    L.append("")
    # サイトごと：数え方が1つ欠けても「来ていない」と見えないよう、Search Console・GA4・simpletrack を必ず並べる
    ga_host = {h: n for (h,), (n,) in ga["by_host"]}
    gsc_host = {urllib.parse.urlparse(s).hostname: v for s, v in gsc.items() if isinstance(v, tuple)}
    hosts = list(dict.fromkeys(list(ST_SITES) + [h for h, v in gsc_host.items() if v[0]] + [h for h, n in ga_host.items() if n >= 5]))
    L.append("■ サイトごと")
    L.append(f"  （Google 検索は Search Console の {gday} のクリック・GA4 は {day} の日本からの人・simpletrack は {day} のボットを除いた訪問者）")
    for h in hosts:
        g = gsc_host.get(h)
        gs = f"Google 検索 {g[0]:,}クリック" if g else "Google 検索 —"
        n = ga_host.get(h, 0)
        gas = f"GA4 {n:,}人" if n else "GA4 0人（GA4 では数えられていない）"
        sp = st["people"].get(h)
        sps = f"simpletrack {sp:,}" if sp is not None else "simpletrack —"
        L.append(f"  {h}")
        L.append(f"      {gs}・{gas}・{sps}")
    L.append("  simpletrack は人のふりをする巡回プログラムも入るので多めに出ます。GA4 は広告ブロックなどで少なめに出ます。")
    L.append("")
    L.append("■ GA4 で数えた人（日本から・GA4 のタグがあるページだけ）")
    L.append(f"  {jp[0]:,}人（操作があった訪問 {jp[1]:,}・表示 {jp[2]:,}・キーイベント {jp[3]}）")
    L.append(f"  参考：GA4 の合計は {ga['total']:,}人（ほとんどが中国などの巡回プログラム）")
    L.append("")
    L.append(f"■ Google 検索（Search Console・{gday} の数）")
    tc = 0
    for s in GSC_SITES:
        v = gsc.get(s)
        host = urllib.parse.urlparse(s).hostname
        if isinstance(v, tuple):
            tc += v[0]
            gan = ga_g.get(host, 0)
            ratio = f"（同じ日の GA4 の訪問 {gan}）"
            L.append(f"  {v[0]:>5,}クリック（表示 {v[1]:,}）  {host}{ratio}")
        elif v is None:
            L.append(f"      0クリック  {host}")
        else:
            L.append(f"  {host}：{v}")
    L.append(f"  合計 {tc:,}クリック（Google 検索から来た人は、この数がいちばん確か）")
    gu, _ge, _gk = src_sum(lambda s, m: s == "google" and m == "organic")
    L.append(f"  （昨日 {day} の速報：GA4 の Google 検索から {gu:,}人。GA4 は少なめに出ます）")
    L.append("")
    L.append(f"■ ほかの検索（GA4・{day}）")
    for name, key in (("Yahoo", "yahoo"), ("Bing", "bing"), ("DuckDuckGo", "duckduckgo")):
        u, _e, _k = src_sum(lambda s, m, key=key: s == key and m == "organic")
        L.append(f"  {u:>5,}人  {name}")
    L.append("")
    L.append(f"■ AI から（{day}・回答のリンクを押した人だけ）")
    shown = False
    for name in sorted(set(AI_REF.values())):
        keys = [k for k, v in AI_REF.items() if v == name]
        u, _e, _k = src_sum(lambda s, m, keys=keys, name=name: any(s == kk or s.endswith("." + kk) for kk in keys) or (name == "ChatGPT" and s == "openai"))
        stn = len(st["ai"].get(name, ()))
        if u or stn:
            shown = True
            L.append(f"  {name}：GA4 {u}人・simpletrack {stn}人")
    if not shown:
        L.append("  なし")
    L.append("")
    xu, _xe, _xk = src_sum(lambda s, m: s in X_REF)
    xs = set().union(*st["x"].values()) if st["x"] else set()
    L.append(f"■ X から（{day}）")
    L.append(f"  simpletrack {len(xs)}人（参照元 t.co・x.com か、URL の #ref=x-…）・GA4 {xu}人")
    for host, v in sorted(st["x"].items(), key=lambda kv: -len(kv[1])):
        L.append(f"    {len(v):>4}人  {host}")
    if st["x_tags"]:
        L.append("  #ref ごと（どのポストから来たか）")
        for tag, v in sorted(st["x_tags"].items(), key=lambda kv: -len(kv[1]))[:15]:
            L.append(f"    {len(v):>4}人  {tag}")
    L.append("  X のアプリから開くと参照元が落ちることが多く、ここに出ない分は GA4 の「直接」に入っています。")
    L.append("")
    L.append("数え方: kgrowth/kgrowth/visitors_daily.py（GA4 は日本で絞る・Google は Search Console の4日前・X は simpletrack の #ref と参照元）")
    return "\n".join(L) + "\n"


def send(subject: str, body: str) -> None:
    e = _env()
    to = e.get("KGROWTH_REPORT_TO") or e.get("KMIND_XREPLY_MAIL_TO")
    if not to:
        raise RuntimeError("宛先（aixec/.env の KGROWTH_REPORT_TO）がありません")
    m = MIMEText(body, "plain", "utf-8")
    m["Subject"] = subject
    m["From"] = e["SMTP_FROM"]
    m["To"] = to
    with smtplib.SMTP_SSL(e["SMTP_HOST"], int(e.get("SMTP_PORT", 465)), context=ssl.create_default_context(), timeout=60) as s:
        s.login(e["SMTP_FROM"], e["SMTP_PASSWORD"])
        s.sendmail(e["SMTP_FROM"], [to], m.as_string())


def run(day: str | None = None, mail: bool = True) -> dict:
    today = dt.datetime.now(JST).date()
    day = day or (today - dt.timedelta(days=1)).isoformat()
    gday = (today - dt.timedelta(days=GSC_LAG_DAYS)).isoformat()
    months = sorted({day[:7], today.isoformat()[:7]})
    note = ""
    try:
        got = _sync_simpletrack(months)
    except Exception as e:  # noqa: BLE001 記録が取れなくても GA4 と Search Console の分は送る
        got, note = {}, f"simpletrack の記録を取れませんでした（{str(e)[:80]}）"
    try:
        got.update(_sync_human(months))
    except Exception as e:  # noqa: BLE001
        note = (note + "\n" if note else "") + f"人の判定の記録を取れませんでした（{str(e)[:80]}）"
    body = build(day, gday)
    if note:
        body = note + "\n\n" + body
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / f"{day}.txt").write_text(body, encoding="utf-8")
    if mail:
        send(f"【来た人の日報】{day}", body)
    return {"items": 1, "status": "ok", "day": day, "fetched": got, "note": note or f"sent {day}"}


def report_job(**_kw) -> dict:
    """kdeck のジョブ。ワーカーの PYTHONPATH には版の違う Python の部品が混ざり GA4 の部品が読めないので、
    手元で確かめた /usr/bin/python3 で、PYTHONPATH を外して別の処理として動かす。"""
    import subprocess
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "GOOGLE_APPLICATION_CREDENTIALS")}
    env["PATH"] = "/home/kojima/.local/bin:" + env.get("PATH", "/usr/bin:/bin")  # gcloud
    root = str(Path(__file__).resolve().parent.parent)
    p = subprocess.run(["/usr/bin/python3", "-m", "kgrowth.visitors_daily", "--json"], cwd=root, env=env,
                       capture_output=True, text=True, timeout=1700)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout)[-800:])
    return json.loads(p.stdout.strip().splitlines()[-1])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--no-mail", action="store_true")
    ap.add_argument("--json", action="store_true", help="最後の行に結果の JSON だけを出す（kdeck のジョブ用）")
    a = ap.parse_args()
    r = run(a.day, not a.no_mail)
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print((REPORT_DIR / f"{r['day']}.txt").read_text())
