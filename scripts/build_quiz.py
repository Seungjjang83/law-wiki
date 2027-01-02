"""위키에서 '민사판례 O/X' 퀴즈를 만든다.  python scripts/build_quiz.py
- O/X: 판시사항의 (적극)·(소극) 표시가 정답. 물음이 둘 이상이거나 앞 문맥이 필요한 것, 변경된 판례와 그 판례를 참조한 판결은 뺀다.
- 법리 카드·판례 변경: data_{호}.py의 DOCTRINES(AI 정리).
결과: quiz/quiz.json(웹 페이지용, 커밋하지 않음), quiz/민사판례_OX퀴즈.html(오프라인 한 파일). 화면은 quiz/index.html을 고친다.
문제 id는 이용자 기록의 열쇠이므로 형식을 바꾸지 않는다.
"""
import collections
import json
import re
import sys
from pathlib import Path
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_pages as B
D=B.load();q=[];drop=collections.Counter()
F=lambda dn:B.DOCTRINES[dn]['분야'] if dn in B.DOCTRINES else ''
for no,d in D.items():
    if no in B.CHANGED_BY: drop['변경된 판례']+=1;continue
    if no not in B.CASES or d.get('옛판례'): continue   # 2003년 이전 판례는 그 뒤 변경·법 개정을 다 확인할 수 없어 문제로 내지 않는다
    c=B.CASES[no];im={x[0]:x for x in c['쟁점']};yo=B.split_items(d['판결요지'])
    raw=re.sub(r'<br\s*/?>','\n',d['판시사항'])
    items={}
    for l in raw.split('\n'):
        l=l.strip();m=re.match(r'^(\[\d+\])\s*(.*)$',l);k=m[1] if m else (k if items and l else '');t=m[2] if m else l
        if t: items[k]=(items.get(k,'')+' '+t).strip()
    for k,t in items.items():
        seg=[s.strip() for s in t.split(' / ')]
        for i,s in enumerate(seg):
            m=re.match(r'^(.*지) ?여부\((원칙적 )?(적극|소극)\)\.?$',s)
            if not m: drop['형식']+=1;continue
            if re.search(r'\((?:[^()]* )?(적극|소극)\)|한 사례',m[1]): drop['복합']+=1;continue
            if re.match(r'^(이때|이 때|이 경우|이러한|이와|위 |그 |여기|나아가|또한|및 |특히|이를|이는|만약|반대로|따라서|그중|이에|그러한|그와|마찬가지)',s) or re.search(r'(^| )위 (경우|규정|조항|법리|법|기간|약정|계약|채권|청구|의무|권리|소송|판결|등기|사유|각|토지|부동산|조합|회사)',s) or (i and re.search(r'이때|이 경우|이러한|위와 같은|(^| )그러한',s)): drop['앞 문맥 필요']+=1;continue
            if not 25<=len(m[1])<=330: drop['길이']+=1;continue
            if '(=' in m[1]: drop['답 일부 포함']+=1;continue
            if any(y['no'] in B.CHANGED_BY and B.CHANGED_BY[y['no']] in D and D[B.CHANGED_BY[y['no']]]['선고일자'].replace('.','')>d['선고일자'].replace('.','') for y in B.parse_cites(d['참조판례'])): drop['변경된 판례 참조']+=1;continue
            if re.search(r'(기준|방법|의미|취지|범위|시기|성격|성질|요건|내용|주체|기산점|정도|대상|상대방|귀속자|사유|효과|책임|소재)(?:\([^)]*\))?,? 및 ',m[1]): drop['물음이 둘']+=1;continue
            x=im.get(k) or (c['쟁점'][0] if len(c['쟁점'])==1 else None)
            q.append((no,k,m[1][:-1]+'가?',(m[2] or '').strip(),m[3],x[3] if x else None,yo.get(k) or yo.get('') or '',bool(d.get('미수록')),i,x[2] if x else '',d['seq'],B.iso(d['선고일자']),d['사건명'].split('[')[0],'전원합의체' if d['전원합의체'] else ''))

def build():
    L=['민법총칙','물권','채권총론','채권각론','불법행위','친족상속','민사소송','민사집행','상사','특별법','공보 미수록'];out=[]
    for no,k,t,pr,a,dn,yo,un,i,ai,seq,dt,nm,en in q:
        e=yo if yo and not un else ''
        if len(e)>1100: e=e[:1100].rsplit(' ',1)[0]+' …'
        o=dict(id=f'{no}{k}{i}',t='ox',f=F(dn) or L[-1],q=t,a=1 if a=='적극' else 0,c=no,s=seq,d=dt,n=nm)
        if pr: o['p']=1
        if en: o['en']=1
        if e: o['e']=e
        elif ai: o['ai']=ai
        if dn: o['l']=dn
        out.append(o)
    for dn,v in B.DOCTRINES.items():
        cs=[]
        for x in v['현재']:
            if x[1] not in cs: cs.append(x[1])
        out.append(dict(id='L'+dn,t='card',f=v['분야'],q=v['정의'],l=dn,b=[[x[0],x[1]] for x in v['현재']],d=max(B.iso(D[c]['선고일자']) for c in cs),cs=[[c,D[c]['seq']] for c in cs]))
        for j,(new,olds,sc,bf,af) in enumerate(v.get('변경이력',[])):
            if new in D and new not in B.CHANGED_BY: out.append(dict(id=f'V{dn}{j}',t='chg',f=v['분야'],q=v['정의'],l=dn,old=bf,new=af,olds=olds,c=new,s=D[new]['seq'],d=B.iso(D[new]['선고일자']),sc=sc))
    return out
if __name__=='__main__':
    o=build();assert len({x['id'] for x in o})==len(o),'문제 id 중복'
    n=collections.Counter(x['t'] for x in o);assert n['ox']>=2000 and n['card']>=1900,f'문제가 비정상적으로 적음 {n}'
    j='[\n'+',\n'.join(json.dumps(x,ensure_ascii=False,separators=(',',':')) for x in o)+'\n]'
    Q=ROOT/'quiz';(Q/'quiz.json').write_text(j,'utf-8',newline='\n')
    h=(Q/'index.html').read_text('utf-8');h=re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\n','',h);i=h.rindex('<script>')
    (Q/'민사판례_OX퀴즈.html').write_text(h[:i]+'<script>window.QUIZ='+j.replace('</','<\\/')+'</script>\n'+h[i:],'utf-8',newline='\n')
    print('O/X',n['ox'],'법리 카드',n['card'],'판례 변경',n['chg'])
