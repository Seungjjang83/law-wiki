"""위키 전체를 위키백과처럼 넘겨 보는 HTML 파일 하나로 만든다. 인터넷·설치 없이 브라우저로 연다.
  python scripts/build_viewer.py            # viewer/민사_판례공보_위키.html
  python scripts/build_viewer.py --web 폴더  # 공개 페이지용: index.html과 본문 묶음(*.bin)을 나눠 저장
화면 틀은 viewer/template.html, 내용은 wiki/의 마크다운 그대로다. 파이썬 표준 라이브러리만 쓴다."""
import base64,gzip,hashlib,json,re,sys
from collections import defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent;WIKI=ROOT/'wiki';OUT=ROOT/'viewer'/'민사_판례공보_위키.html'
LINK=re.compile(r'\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\\?\|[^\]]+)?\]\]')
def parse(t):
    if not t.startswith('---\n'): return {},t
    e=t.index('\n---',4);fm={};key=None
    for l in t[4:e].split('\n'):
        m=re.match(r'([^\s:#-][^:]*):\s*(.*)$',l)
        if m: key=m[1].strip();v=re.sub(r'\s+#.*$','',m[2]).strip().strip('"');fm[key]=[] if v=='[]' else v
        elif key and l.strip().startswith('- '):
            if not isinstance(fm[key],list): fm[key]=[]
            fm[key].append(l.strip()[2:].strip().strip('"'))
    return fm,t[e+4:].lstrip('\n')
def pack(o): return gzip.compress(json.dumps(o,ensure_ascii=False,separators=(',',':')).encode(),9,mtime=0)
SHOW={'판례':['사건번호','병합사건','사건명','선고일자','판결유형','재판부','사건종류','결론','공보','status','변경판례','변경한판례','작성상태','법리'],'법리':['분야','판례수','관련조문','최종갱신'],'조문':['법령','조문','판례수']}
def main():
    P=[];files=[p for p in sorted(WIKI.rglob('*.md'))]+[ROOT/'CLAUDE.md']
    vol={}
    for p in files:
        rel=p.relative_to(WIKI).with_suffix('').as_posix() if p.is_relative_to(WIKI) else 'CLAUDE'
        fm,b=parse(p.read_text('utf-8'));top=rel.split('/')[0];y=top if top in('판례','법리','조문','공보') else {'index':'대문','CLAUDE':'규약'}.get(top,'문서')
        h=re.match(r'# (.+)\n',b);title=h[1].strip() if h else rel.split('/')[-1]
        if h: b=b[h.end():].lstrip('\n')
        q=dict(id=rel if y=='조문' else rel.split('/')[-1],k=rel,t=title,y=y,c=[y],a=fm.get('aliases') or [],d=str(fm.get('선고일자') or ''),s=int(fm.get('stub')=='true'))
        if y=='판례':
            q['c'].append('판례/스텁' if q['s'] else '판례/본 수집')
            if fm.get('재판부')=='전원합의체': q['c'].append('판례/전원합의체')
            if fm.get('status') in('변경됨','일부변경'): q['c'].append('판례/변경된 판례')
            if fm.get('작성상태'): q['c'].append('판례/공보 미수록')
            if fm.get('결론'): q['m']=fm['결론']
            n=fm.get('판례정보일련번호')
            if n: q['q']=n
        elif y in('법리','조문'): q['c'].append('/'.join(rel.split('/')[:2]))
        elif y=='공보' and fm.get('호'):
            for x in LINK.findall(b): vol.setdefault(x.strip(),'공보/제%s호'%fm['호'])
        i={k:fm[k] for k in SHOW.get(y,[]) if fm.get(k)}
        if i: q['i']=i
        P.append((q,b,fm))
    by={q['id']:q for q,_,_ in P};assert len(by)==len(P),'이름이 겹치는 페이지가 있습니다'
    back=defaultdict(set)
    for q,b,fm in P:
        if q['y']=='판례' and q['id'] in vol: q['c'].append(vol[q['id']])
        for x in LINK.findall(b+json.dumps(fm,ensure_ascii=False)):
            x=x.strip();x=x if x in by else x.split('/')[-1]
            if x in by and x!=q['id'] and q['y'] in('판례','법리','조문','공보'): back[x].add(q['id'])
    num=0;size=0;S=[{}]
    for q,b,_ in P:
        if size>3_000_000: S.append({});num+=1;size=0
        S[num][q['id']]=b;q['n']=num;size+=len(b.encode());q['b']=sorted(back[q['id']])
    web=Path(sys.argv[sys.argv.index('--web')+1]) if '--web' in sys.argv else None;out=web/'index.html' if web else OUT
    if web:
        web.mkdir(parents=True,exist_ok=True)
        for f in web.glob('*.bin'): f.unlink()
    data=[]
    for n,o in [('meta',[q for q,_,_ in P])]+[(f'b{i}',s) for i,s in enumerate(S)]:
        z=pack(o)
        if web: (web/f'{n}.bin').write_bytes(z);data.append(f'<script type="text/plain" id="{n}" data-src="{n}.bin?v={hashlib.md5(z).hexdigest()[:8]}"></script>')
        else: data.append(f'<script type="text/plain" id="{n}">{base64.b64encode(z).decode()}</script>')
    data='\n'.join(data)
    c=[q for q,_,_ in P if '판례/본 수집' in q['c']];t=(ROOT/'viewer'/'template.html').read_text('utf-8')
    t=t.replace('{{RANGE}}',f'{len(c):,}건 ({min(q["d"] for q in c)[:4]}~{max(q["d"] for q in c)[:4]}년 선고)').replace('{{DATA}}',data)
    if web: t=t.replace('<title>','<meta name="robots" content="noindex">\n<title>',1)
    out.write_text(t,'utf-8',newline='\n');print(f'문서 {len(P):,} · 판례 {len(c):,} · {sum(f.stat().st_size for f in (web.iterdir() if web else [out]))/1e6:.1f}MB → {out}')
if __name__=='__main__': main()
