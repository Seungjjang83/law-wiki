"""판례위키 검색·인용 검증·로컬 LLM 질의. 파이썬 표준 라이브러리만 쓰고 인터넷이 필요 없다.
  python legal_rag.py search "시효완성 후 일부 변제와 시효이익 포기"
  python legal_rag.py show 2021다252977
  python legal_rag.py statute 민법 제184조
  python legal_rag.py check 준비서면.txt                     # 문서 속 판례 인용 검증(파일이나 문장)
  python legal_rag.py ask "질문" --model 모델이름             # Ollama
다른 프로그램에서는 import legal_rag 후 search(), check(), ask()를 쓴다.
원칙: 변경된 판례는 근거로 내지 않고 따로 알린다. AI가 쓴 정리는 찾는 데만 쓰고, 근거로는 판결 원문만 낸다."""
import argparse,json,re,sqlite3,sys,urllib.request
from pathlib import Path
DB=Path(__file__).with_name('판례위키.db')
STOP={'하는','하여','에서','으로','있는','경우','여부','대한','관한','한다','무엇','인지','인가','나요','까요','어떤','어떻','하면','되는','되나','있나','수도','어떠'}
WORD=re.compile(r'[0-9A-Za-z가-힣一-龥]+')
NO=re.compile(r'(?<![\d가-힣])(\d{2,4}(?:다카|재다|카기|카확|다|마|그|두|도|므|스|후|허|누|나|가합|가단|헌가|헌마|헌바)\d+)')
CITE=re.compile(r'(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(?:선고|자|고지)\s*(\d{2,4}[가-힣]{1,3}\d+)')
LAWART=re.compile(r'([가-힣·ㆍ]+(?: [가-힣·ㆍ]+)*?)\s*(제\d+조(?:의\d+)?)')
def bigrams_all(s): return ' '.join(w[i:i+2] for w in WORD.findall(s) for i in range(max(1,len(w)-1)))
def bigrams(s): return [b for b in dict.fromkeys(bigrams_all(s).split()) if b not in STOP]
_c={}
def con(path=None):
    p=str(path or DB)
    if p not in _c:
        if not Path(p).exists(): raise FileNotFoundError(f'{p} 가 없습니다. 위키 폴더에서 python scripts/build_rag.py 를 실행해 만드십시오.')
        _c[p]=sqlite3.connect(p,check_same_thread=False);_c[p].row_factory=sqlite3.Row
    return _c[p]
def _rows(s,*a): return con().execute(s,a).fetchall()
def notes(c):
    """판례 한 건에 붙는 주의 문구"""
    r=[]
    if c['status'] in('변경됨','일부변경'): r.append(f"{c['status']}: {c['changed_by']} 판결로 변경")
    old=_rows("SELECT DISTINCT x.cited_no n,COALESCE(k.changed_by,s.changed_by) b FROM citations x LEFT JOIN case_numbers y ON y.no=x.cited_no LEFT JOIN cases k ON k.id=y.case_id LEFT JOIN stubs s ON s.no=x.cited_no WHERE x.case_id=? AND (k.status='변경됨' OR s.status='변경됨')",c['id'])
    old=[o for o in old if c['no'] not in (o['b'] or '') and not any((d:=_rows('SELECT date FROM cases WHERE no=?',b)) and d[0]['date']<=c['date'] for b in (o['b'] or '').split(','))]
    if old: r.append('이 판결이 인용한 '+', '.join(f"{o['n']}(→ {o['b']})" for o in old[:4])+'이 뒤에 변경되었으므로 지금도 유효한지 확인할 것')
    if '파기' in (c['result'] or '') and '자판' not in c['result']: r.append('파기환송 사건(환송 후 결론은 이 자료에 없음)')
    if c['date']<'2004-01-01': r.append('2003년 이전 판례: 그 뒤의 판례 변경이나 법 개정으로 지금도 유효한지 확인할 것')
    elif c['draft']: r.append('판례공보 미수록')
    return r
WEIGHT={'판결요지':1.3,'판시사항':1.3,'AI 정리':1.05,'법리':1.0,'판결이유':1.0}
def search(query,k=8,opinions=False,changed=False,since=''):
    """관련 판례 k건. 각 항목의 text는 질문과 가장 가까운 판결 원문 조각이다.
    changed=True면 변경된 판례도 포함, opinions=True면 반대·별개·보충의견도 포함, since='2015-01-01'이면 그 뒤 선고분만"""
    b=bigrams(query)
    if not b: return []
    hit=_rows('SELECT c.*,-bm25(fts) s FROM fts JOIN chunks c ON c.rowid=fts.rowid WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT 600',' OR '.join(f'"{x}"' for x in b))
    S={};best={};why={}
    for r in hit:
        if r['opinion'] in('반대의견','별개의견','보충의견') and not opinions: continue
        if r['case_id']:
            v=r['s']*WEIGHT[r['section']];c=r['case_id'];S.setdefault(c,[]).append(v)
            if not r['ai'] and v>best.get(c,(0,))[0]: best[c]=(v,r)
    top=max((max(v) for v in S.values()),default=1)
    score={c:max(v)+.12*sum(sorted(v,reverse=True)[1:4]) for c,v in S.items()}
    for i,r in enumerate([r for r in hit if r['section']=='법리'][:6]):   # 잘 맞는 법리 페이지가 근거로 삼은 판례를 올린다
        for x in _rows('SELECT case_id FROM doctrine_cases WHERE title=?',r['title']):
            c=x['case_id'];score[c]=score.get(c,top*.45)+top*.28*(r['s']/max(top,r['s']))/(1+.35*i);why.setdefault(c,r['title'])
    for law,art in LAWART.findall(query):
        for x in _rows('SELECT DISTINCT case_id FROM statutes WHERE law=? AND article=?',law.split()[-1] if len(_rows('SELECT 1 FROM statutes WHERE law=? LIMIT 1',law))==0 else law,art):
            if x['case_id'] in score: score[x['case_id']]+=top*.12
    out=[]
    for c in sorted(score,key=score.get,reverse=True):
        k0=_rows('SELECT * FROM cases WHERE id=?',c)
        if not k0: continue
        k0=k0[0]
        if (k0['status']=='변경됨' and not changed) or k0['date']<since: continue
        r=best.get(c)
        if r: sec,op,txt=r[1]['section'],r[1]['opinion'],r[1]['text']
        else:
            z=_rows("SELECT * FROM chunks WHERE case_id=? AND ai=0 AND opinion IN('','다수의견') ORDER BY section!='판결요지',section!='판시사항',rowid LIMIT 1",c)
            if not z: continue
            sec,op,txt=z[0]['section'],z[0]['opinion'],z[0]['text']
        out.append(dict(id=c,no=k0['no'],cite=k0['cite'],name=k0['name'],date=k0['date'],result=k0['result'],status=k0['status'],section=sec,opinion=op,text=txt,issues=k0['issues'],notes=notes(k0),doctrine=why.get(c,''),url=k0['url'],score=round(score[c],2)))
        if len(out)>=k: break
    return out
def changed_cases(results):
    """검색 결과와 같은 쟁점에서 변경된 종전 판례"""
    r={}
    for x in results:
        for t in _rows('SELECT DISTINCT old_no,by_no,title,scope FROM changes WHERE by_no=? OR title=?',x['no'],x['doctrine']): r[t['old_no']]=dict(t)
    return list(r.values())
def statute(law,article): return [dict(r) for r in _rows('SELECT DISTINCT c.id,c.cite,c.name,c.issues,c.status FROM statutes s JOIN cases c ON c.id=s.case_id WHERE s.law=? AND s.article=? ORDER BY c.date DESC',law,article)]
def check(text):
    """문서에 적힌 대법원·헌법재판소 사건번호를 DB와 대조한다. 선고일자가 적혀 있으면 날짜도 대조한다."""
    D={}
    for y,m,d,n in CITE.findall(text): D.setdefault(n,set()).add(f'{y}-{int(m):02}-{int(d):02}')
    out=[]
    for n in dict.fromkeys(NO.findall(text)):
        h=_rows('SELECT k.* FROM case_numbers x JOIN cases k ON k.id=x.case_id WHERE x.no=? ORDER BY k.date',n);s=_rows('SELECT * FROM stubs WHERE no=?',n);r=_rows('SELECT court,cited_date FROM citations WHERE cited_no=? GROUP BY cited_date ORDER BY COUNT(*) DESC',n)
        true=[x['date'] for x in h] or [x['date'] for x in s if x['date']] or [x['cited_date'] for x in r]
        ch=next((x for x in [*h,*s] if x['status'] in('변경됨','일부변경')),None)
        if D.get(n) and true and not D[n]&set(true): a=('날짜 불일치',f"문서 {', '.join(sorted(D[n]))} / 자료 {', '.join(true[:3])}"+(f" ({ch['status']}: {ch['changed_by']})" if ch else ''))
        elif ch: z=_rows('SELECT scope FROM changes WHERE old_no=? LIMIT 1',n);a=(ch['status'],f"{ch['changed_by']} 판결로 변경. 범위: {z[0]['scope'] if z else '판결문 확인'}")
        elif h: a=('수록',h[0]['cite']+(' · 2003년 이전 판례(지금도 유효한지 확인)' if h[0]['date']<'2004-01-01' else ' · 판례공보 미수록' if h[0]['draft'] else ''))
        elif s or r: a=('간접확인',f"{(s or r)[0]['court'] or '대법원'} {true[0] if true else ''} · 수록 판례가 인용한 판례(원문은 이 자료에 없음)")
        else: a=('미확인','자료에 없음. 수록 범위 밖이거나 잘못된 번호일 수 있으므로 원문 확인 필요')
        out.append(dict(no=n,status=a[0],detail=a[1]))
    return out
def prompt(q,ev,old):
    e='\n\n'.join(f"[근거{i}] {x['cite']} ({x['section']}{', '+x['opinion'] if x['opinion'] else ''})"+''.join(f"\n주의: {n}" for n in x['notes'] if n!='판례공보 미수록')+f"\n{x['text']}" for i,x in enumerate(ev,1))
    o=''.join(f"\n- {x['old_no']}: {x['by_no']} 판결로 변경 ({x['scope'][:160]})" for x in old[:6])
    return f"""당신은 한국 법률 문서 작성을 돕는 보조자입니다. 아래 근거만 사용해 답하십시오.
- 근거에 없는 판례나 조문은 쓰지 마십시오. 근거가 부족하면 부족하다고 쓰십시오.
- 문장 끝에 근거 번호를 [근거1]처럼 표시하고, 선고일자와 사건번호는 근거에 적힌 그대로 옮기십시오.
- 당사자의 주장이나 원심의 판단을 대법원의 판단처럼 쓰지 마십시오.
- '주의'가 붙은 근거를 쓸 때는 그 사실을 밝히십시오.

{e}
"""+(f"\n[변경된 종전 판례: 현재 법리로 인용 금지]{o}\n" if o else '')+f"\n질문: {q}\n답변:"
def generate(text,model,url,ctx):
    body=json.dumps(dict(model=model,prompt=text,stream=False,options=dict(temperature=0.1,num_ctx=ctx))).encode()
    a=json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(url+'/api/generate',body,{'Content-Type':'application/json'}),timeout=1800))['response']
    return re.sub(r'<think>.*?</think>','',a,flags=re.S).strip()
def ask(q,model,url='http://localhost:11434',k=6,ctx=12288,expand=False):
    """expand=True면 먼저 모델에게 질문을 법률 용어로 바꾸게 한 뒤 검색한다(일상어 질문에 유리, 호출 1회 추가)"""
    w=generate(f'다음 질문으로 대법원 민사 판례를 찾으려 한다. 판결문에 나올 법률 용어 검색어만 5~10개, 쉼표로 구분해 한 줄로 쓰라. 설명과 사건번호는 쓰지 마라.\n질문: {q}',model,url,2048)[:200] if expand else ''
    ev=search(q+' '+w,k);old=changed_cases(ev);a=generate(prompt(q,ev,old),model,url,ctx);given=' '.join(x['cite']+' '+x['text'] for x in ev);c=check(a)
    for x in c: x['in_evidence']=x['no'] in given
    return dict(answer=a,terms=w,evidence=ev,changed=old,citations=c)
def main():
    for s in (sys.stdout,sys.stderr):
        if hasattr(s,'reconfigure'): s.reconfigure(errors='replace')
    p=argparse.ArgumentParser(formatter_class=argparse.RawDescriptionHelpFormatter,description=__doc__);p.add_argument('cmd',choices=['search','show','statute','check','ask','info']);p.add_argument('q',nargs='*');p.add_argument('--model');p.add_argument('--url',default='http://localhost:11434');p.add_argument('-k',type=int,default=6);p.add_argument('--since',default='');p.add_argument('--expand',action='store_true',help='ask에서 질문을 법률 용어로 바꿔 검색');p.add_argument('--changed',action='store_true',help='변경된 판례도 포함');a=p.parse_args();t=' '.join(a.q)
    if a.cmd=='info':
        for r in _rows('SELECT * FROM meta'): print(r['k'],r['v'])
    elif a.cmd=='search':
        R=search(t,a.k,changed=a.changed,since=a.since)
        for i,x in enumerate(R,1): print(f"{i}. {x['cite']} [{x['name']}] {x['result']}\n   ({x['section']}{' '+x['opinion'] if x['opinion'] else ''}) {x['text'][:260]}"+''.join(f"\n   ※ {n}" for n in x['notes'])+'\n')
        for x in changed_cases(R): print(f"변경된 종전 판례: {x['old_no']} → {x['by_no']} ({x['scope'][:120]})")
    elif a.cmd=='show':
        for c in _rows('SELECT k.* FROM case_numbers x JOIN cases k ON k.id=x.case_id WHERE x.no=?',t.strip()): print(f"{c['cite']} [{c['name']}] {c['result']}\n"+''.join(f"※ {n}\n" for n in notes(c))+f"\n[판시사항]\n{c['issues']}\n\n[판결요지]\n{c['gist'] or '(없음)'}\n\n{c['url']}")
    elif a.cmd=='statute':
        for x in statute(' '.join(a.q[:-1]),a.q[-1]): print(f"● {x['cite']} {x['name']} {x['status'] if x['status']!='유효' else ''}\n  {x['issues'][:200]}\n")
    elif a.cmd=='check':
        f=Path(t)
        try: raw=f.read_bytes() if f.is_file() else None
        except OSError: raw=None
        if raw is not None:
            if raw[:4] in(b'PK\x03\x04',b'\xd0\xcf\x11\xe0',b'%PDF'): p.error('한글·워드·PDF 파일은 텍스트(.txt)로 저장한 뒤 검사하십시오.')
            try: t=raw.decode('utf-8-sig')
            except UnicodeDecodeError: t=raw.decode('cp949',errors='replace')
        for x in check(t): print(f"{x['no']}  {x['status']}  {x['detail']}")
    else:
        if not a.model: p.error('--model 이 필요합니다')
        r=ask(t,a.model,a.url,a.k,expand=a.expand);print(r['answer'],'\n\n[인용 검증]')
        for x in r['citations']: print(x['no'],x['status'],'근거에 있음' if x['in_evidence'] else '※ 근거에 없던 사건번호','-',x['detail'])
if __name__=='__main__': main()
