#!/usr/bin/env python3
"""oss_demand.py が落とした GSC を OSS 別に集計する。ページの名前（/oss/ の slug・動画と記事の題名）で OSS に割り当てる。"""
import json, re, glob, collections
from pathlib import Path
W=Path(__file__).resolve().parents[2]; O=sorted((W/"kgrowth/outputs").glob("oss_demand_*"))[-1]
g=json.loads((O/"gsc.json").read_text())
cat={}
for f in ("oss-catalog-harvested","oss-catalog"):
    for x in json.loads((W/f"kpayload/data/{f}.json").read_text()): cat[x["slug"]]=x
def jt(i):
    p=W/f"kurage/storage/jobs/{i}.json"
    try: d=json.loads(p.read_text())
    except Exception: return ""
    return str(d.get("title") or d.get("display_title") or d.get("summary_title") or "")
vt={}
for f in glob.glob(str(W/"vwork/blog/*.md"))+glob.glob(str(W/"vwork/articles/*.md")):
    m=re.search(r'^title:\s*"?(.*?)"?\s*$',open(f,errors="ignore").read(3000),re.M); vt[Path(f).stem]=m[1] if m else ""
def title(u):
    m=re.search(r"kuragev\.php\?.*?id=([0-9a-f]{16})",u)
    if m: return jt(m[1])
    m=re.search(r"/vibeblog/([^/.]+)\.html",u)
    if m: return vt.get(m[1],"")
    return ""
stop={"signal","notes","open","memos","focus","element","jan","zed","monitor","plane","wave","motion","spark","flow","agent","claude","openai","studio","chat","docs","forms","calendar","video","photos","search","browser","react","python","linux","apache","google","github","docker","chrome","storybook","trends","dify kit","gemini","skills","codex","shorts","video","short","vibe","deep","mirage"}
kits=dict(re.findall(r"^  '?([\w.-]+)'?: \{ id: '([0-9a-f]{16})'",(W/"kpayload/scripts/kapp-kits.ts").read_text(),re.M))
id2=collections.defaultdict(set)
for s,i in kits.items(): id2[i].add(s)
# 題名で OSS に割り当てるのは、普通の単語と紛れない名前だけ（大文字の混じり・記号・数字を含む、または6字以上で下の一般語でない）
generic={"project","excel","turbo","viewer","desktop","wiki","cube","webapp","server","system","manager","editor","reader","player","tracker","shelter","people","security","design","mobile","office","twitter","youtube","notion","github","wordpress","laravel","filament","payload","trello","markdown","mcp-server","android","discord","telegram","rails","django","nextjs","next.js"}
names=[(s,x["name"]) for s,x in cat.items() if len(x["name"])>=4 and x["name"].lower() not in stop|generic]
rx={s:re.compile(r"(?<![A-Za-z0-9])"+re.escape(n)+r"(?![A-Za-z0-9])",re.I) for s,n in names}
agg=collections.defaultdict(lambda:[0,0,collections.Counter()]); pages=[]
for b in g["rows"]:
    if b["dims"]!=["page"]: continue
    for u,c,i,p in b["rows"]:
        t=title(u); m=re.search(r"/(?:oss|ai-system)/([^/?#]+)/?",u); pages.append((c,i,p,b["site"],b["type"],u,t))
        k=re.search(r"app\.php\?id=([0-9a-f]{16})|/ai-2days-([\w-]+)",u) if b["site"]=="kappstore" else None
        hit={m[1]} if m and m[1] in cat else (id2.get(k[1],set()) if k[1] else {k[2]}&set(cat)) if k else ({s for s,r in rx.items() if r.search(t)} if t else set())
        for s in hit: a=agg[s]; a[0]+=c; a[1]+=i; a[2][re.sub(r"https?://[^/]+","",u)[:70]]+=c
pages.sort(key=lambda x:(-x[0],-x[1]))
json.dump(pages,open(O/"pages.json","w"),ensure_ascii=False)
json.dump(sorted([[s,cat.get(s,{"name":s})["name"],a[0],a[1],a[2].most_common(4)] for s,a in agg.items()],key=lambda x:(-x[2],-x[3])),open(O/"oss.json","w"),ensure_ascii=False)
