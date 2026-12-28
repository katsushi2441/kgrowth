#!/usr/bin/env python3
"""知恵袋と X（Yahoo! リアルタイム検索）から、システム・AI の困りごとを集める（2026-12-29）。

  /usr/bin/python3 scripts/komarigoto_collect.py            # → outputs/komarigoto_<日付>.json

何のためか（2026-12-29 ユーザー「Xや知恵袋で相談されてるような課題に、chatgptが答えるときに、
エクスブリッジのサイトから答えを拾ってリンクつけて回答してくれることだよ」）:
人が実際に聞いている言い方と量を見て、困りごとに答えるページの題名を決める。

- 知恵袋: 検索結果の件数（totalHits）と、上位の質問の題名・日付・URL。
- X: Yahoo! リアルタイム検索の件数（直近の分）と、上位の投稿の本文。
- 取るのは検索結果のページだけ。1件ごとに2秒あける。
- 集めた文はページの題名を決めるための資料。そのままページに写さない・元の投稿へリンクしない。
"""
import datetime
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"

# group: biz＝業務のシステムの困りごと（exbridge.jp の困りごとページ）／agent＝AI・エージェントの技術の困りごと（AIエージェント開発トラッカー）
QUERIES = {
    "biz": [
        "FAX 注文 入力 手間", "手書き 伝票 データ化", "PDF 表 エクセル 変換", "エクセル 在庫管理 限界", "在庫管理 アプリ 小さい会社",
        "顧客管理 エクセル 限界", "見積書 作成 時間がかかる", "請求書 作成 楽にしたい", "インボイス 請求書 システム 小規模", "勤怠管理 無料 小規模",
        "シフト表 作成 大変", "日報 管理 効率化", "予約 電話対応 大変", "問い合わせ 同じ質問 対応", "メール 返信 時間がかかる",
        "名刺 管理 方法", "経費精算 面倒", "社内 情報共有 うまくいかない", "ホームページ 更新 自分でできない", "kintone 高い",
        "SaaS 月額 高い 解約", "業務システム 作りたい 費用", "業務効率化 何から始める", "中小企業 DX 何から", "電子帳簿保存法 対応 小規模",
        "受発注 システム 中小", "エクセル マクロ 作った人 辞めた", "紙の書類 デジタル化 方法",
    ],
    "agent": [
        "ChatGPT 会社 情報漏洩", "ChatGPT 業務 使い方", "生成AI 社内 ルール", "ローカルLLM 会社", "ローカルLLM PC スペック",
        "Ollama 使い方", "Claude Code 使い方", "Claude Code 料金", "Codex 使い方", "MCP とは",
        "MCPサーバー 作り方", "AIエージェント 作り方", "AIエージェント 業務 自動化", "RAG 社内文書", "社内文書 AI 検索",
        "ブラウザ操作 自動化 AI", "RPA AI 置き換え", "AI 議事録 無料", "n8n 使い方", "Dify 使い方",
        "AI GPU 中古", "AI 画像生成 商用利用", "AI 動画生成 無料", "AI 文字起こし 無料", "AI OCR 手書き",
    ],
}


def get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ja"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def chiebukuro(q: str) -> dict:
    b = get("https://chiebukuro.yahoo.co.jp/search?" + urllib.parse.urlencode({"p": q, "type": "list"}))
    m = re.search(r'"totalHits":(\d+)', b)
    items = []
    # 1件ずつの枠（li）に、題名（h3 の中のリンク）・答えの抜粋・日付がある。h3 がリンクより前に来る（2026-12-29）
    for blk in b.split('<li class="ListSearchResults_listSearchResults__listItem')[1:16]:
        u = re.search(r'question_detail/(q\d+)', blk)
        t = re.search(r'<a href="https://detail\.chiebukuro[^"]*"[^>]*>(.*?)</a>', blk, re.S)
        d = re.search(r'(20\d\d/\d{1,2}/\d{1,2})', blk)
        if u and t:
            items.append({"id": u.group(1), "title": html.unescape(re.sub(r"<[^>]+>", "", t.group(1))).strip(), "date": d.group(1) if d else ""})
    seen, out = set(), []
    for it in items:
        if it["id"] not in seen:
            seen.add(it["id"]); out.append(it)
    return {"hits": int(m.group(1)) if m else None, "items": out[:10]}


def realtime(q: str) -> dict:
    b = get("https://search.yahoo.co.jp/realtime/search?" + urllib.parse.urlencode({"p": q}))
    m = re.search(r'"totalResultsAvailable":(\d+)', b)
    texts = [re.sub(r"\s+", " ", t.replace("\\tSTART\\t", "").replace("\\tEND\\t", "").replace("\\n", " ")).strip()
             for t in re.findall(r'"displayText":"((?:[^"\\]|\\.)*)"', b)]
    texts = [json.loads(f'"{t}"') if "\\u" in t else t for t in texts]
    return {"hits": int(m.group(1)) if m else None, "texts": texts[:10]}


def main() -> int:
    out = {"collected_at": datetime.datetime.now().isoformat(timespec="seconds"), "queries": []}
    for group, qs in QUERIES.items():
        for q in qs:
            row = {"group": group, "q": q}
            for name, fn in (("chiebukuro", chiebukuro), ("x", realtime)):
                try:
                    row[name] = fn(q)
                except Exception as e:  # noqa: BLE001
                    row[name] = {"error": str(e)}
                time.sleep(2)
            print(f"{group:5} {q:28} 知恵袋 {row['chiebukuro'].get('hits')}  X {row['x'].get('hits')}", flush=True)
            out["queries"].append(row)
    p = ROOT / "outputs" / f"komarigoto_{datetime.date.today():%Y%m%d}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("→", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
