#!/usr/bin/env python3
"""全サイトのページに GA4（G-BP0650KDFR）と simpletrack が入っているかを、サイトマップから抜き出して確かめる（2026-12-28）。
   /usr/bin/python3 scripts/tag_audit.py [1サイトマップあたりの件数=15]
   結果は outputs/tag_audit_<日付>.tsv。パスの最初の階層ごとに、欠けている数を出す。"""
import html, re, sys, random, time, collections, urllib.request, concurrent.futures as cf, datetime, pathlib
N = int(sys.argv[1]) if len(sys.argv) > 1 else 15
HOSTS = ['https://kurage.exbridge.jp', 'https://exbridge.jp', 'https://www.exdirect.net', 'https://xb4g.com', 'https://kappstore.exbridge.jp', 'https://aixec.exbridge.jp', 'https://proto.exbridge.jp']
UA = 'Mozilla/5.0 (tag-audit; exbridge)'
def get(u, t=25):
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8'}), timeout=t) as r:
            return r.status, r.read().decode('utf-8', 'replace'), r.headers.get('Content-Type', '')
    except Exception as e:
        return getattr(e, 'code', 0), '', ''
def sitemaps(h):
    st, txt, _ = get(h + '/robots.txt')
    sm = re.findall(r'(?im)^sitemap:\s*(\S+)', txt) or [h + '/sitemap.xml']
    out, seen = [], set()
    while sm:
        u = sm.pop(0)
        if u in seen or len(seen) > 400: continue
        seen.add(u); st, x, _ = get(u, 60)
        locs = [html.unescape(u) for u in re.findall(r'<loc>\s*([^<\s]+)\s*</loc>', x)]
        if '<sitemapindex' in x: sm += locs
        else: out.append((u, locs))
    return out
rows = []
def check(u):
    st, html, ct = get(u)
    if 'html' not in ct: return None
    return (u, st, 'G-BP0650KDFR' in html, 'simpletrack' in html)
todo = []
for h in HOSTS:
    for sm, locs in sitemaps(h):
        for u in random.sample(locs, min(N, len(locs))): todo.append(u)
todo = sorted(set(todo))
with cf.ThreadPoolExecutor(8) as ex:
    for r in ex.map(check, todo):
        if r: rows.append(r)
agg = collections.defaultdict(lambda: [0, 0, 0, []])
for u, st, ga, stk in rows:
    if st != 200: continue
    m = re.match(r'https?://([^/]+)(/[^/]*)?', u); k = m.group(1) + (m.group(2) or '/')
    if not re.search(r'/[^/.]*$', k) and k.count('/') == 1: pass
    k = re.sub(r'(/[^/]*\.(html|php)).*$', '/（直下のページ）', k)
    a = agg[k]; a[0] += 1; a[1] += (not ga); a[2] += (not stk)
    if (not ga or not stk) and len(a[3]) < 2: a[3].append(u)
day = datetime.date.today().strftime('%Y%m%d')
out = pathlib.Path(__file__).resolve().parent.parent / 'outputs' / f'tag_audit_{day}.tsv'; out.parent.mkdir(exist_ok=True)
out.write_text('url\tstatus\tga4\tsimpletrack\n' + ''.join(f'{u}\t{s}\t{int(g)}\t{int(t)}\n' for u, s, g, t in rows))
print(f'調べたページ {len(rows)}（200 は {sum(1 for r in rows if r[1]==200)}）→ {out}')
print('場所\t調べた\tGA4なし\tsimpletrackなし\t例')
for k, (n, ng, ns, ex) in sorted(agg.items()):
    if ng or ns: print(f'{k}\t{n}\t{ng}\t{ns}\t{" ".join(ex)}')
print('（ここに出ない場所は、調べたページすべてに両方入っていた）')
print('両方そろっていた場所:', ', '.join(f'{k}({v[0]})' for k, v in sorted(agg.items()) if not v[1] and not v[2]))
