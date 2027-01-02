"""위키 → 로컬 LLM용 검색 자료. 사용: python scripts/build_rag.py [출력 폴더, 기본 rag]
  판례위키.db     SQLite 검색 DB(표준 라이브러리만으로 읽음)
  chunks.jsonl    임베딩 모델에 넣을 조각(--jsonl 을 붙일 때만)
  legal_rag.py    검색·인용 검증·질의 프로그램(scripts/legal_rag.py 사본)
원문(판시사항·판결요지·판례내용)은 raw/에서, 상태(유효·변경됨)와 법리는 wiki/ 페이지에서 읽는다. AI가 쓴 글은 ai=1로 구분한다."""
import json,re,shutil,sqlite3,sys
from pathlib import Path
sys.dont_write_bytecode=True;ROOT=Path(__file__).resolve().parent.parent;sys.path.insert(0,str(ROOT/'scripts'))
import build_pages as B,unreported as U
from legal_rag import bigrams_all
W=ROOT/'wiki'
CASE=re.compile(r'(대법원|헌법재판소)\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(?:선고|자|고지)\s*([0-9]{2,4}[가-힣]{1,3}[0-9]+(?:\s*,\s*[0-9]+(?![0-9]*\.))*)')
def fm(t):
    """머리말을 {키: 문자열 또는 목록}으로"""
    r={};k=None
    for l in t.split('\n---',1)[0].split('\n')[1:]:
        m=re.match(r'([가-힣A-Za-z]+):\s*(.*)',l)
        if m: k=m[1];r[k]=re.sub(r'\s+#.*','',m[2]).strip()
        elif l.startswith('  - ') and k: r[k]=(r[k] if isinstance(r[k],list) else [])+[l[4:].strip().strip('"')]
    return r
def sec(t,n):
    m=re.search(rf'^## {n}[^\n]*\n(.*?)(?=^## |^---$|\Z)',t,re.S|re.M);return m[1].strip() if m else ''
def links(x): return re.findall(r'\[\[([^\]|]+)',' '.join(x) if isinstance(x,list) else x or '')
def plain(s): return re.sub(r'\*\*|^- ','',re.sub(r'\[\[(?:[^\]|]*\|)?([^\]]*)\]\]',r'\1',s),flags=re.M).strip()
def nums(s):
    r=[x.strip() for x in s.split(',')];p=re.match(r'\d+[가-힣]+',r[0])[0];return [x if re.match(r'\d+[가-힣]',x) else p+x for x in r]
def cut(txt,n=800):
    b='';r=[]
    for p in [x.strip() for x in txt.split('\n') if x.strip()]:
        while len(p)>n*1.5:
            k=p.rfind('. ',0,n);k=k+1 if k>200 else n
            if b: r.append(b);b=''
            r.append(p[:k]);p=p[k:].strip()
        if b and len(b)+len(p)>n: r.append(b);b=''
        b+=('\n' if b else '')+p
    return r+([b] if b else [])
def opinion(p,cur):
    q=p.strip();m=re.match(r'^(?:\d+\.\s*)?\[?(?:다수의견|별개의견|반대의견)?(?:에 대한 )?\[?대법관[^.\]]{2,120}?(별개의견|반대의견|보충의견)\]?',q)
    if m: return m[1]
    if re.match(r'^\d+\.\s*(?:다수의견|별개의견|반대의견)에 대한 .{2,80}?보충의견',q): return '보충의견'
    return '다수의견' if q.startswith('[다수의견]') else cur
def seg(txt,en):
    cur='다수의견' if en else '';b=[];r=[]
    for p in txt.split('\n'):
        o=opinion(p,cur) if en else cur
        if o!=cur and b: r.append((cur,'\n'.join(b)));b=[]
        cur=o;b.append(p)
    return r+[(cur,'\n'.join(b))]
def main():
    a=[x for x in sys.argv[1:] if not x.startswith('--')];out=Path(a[0]) if a else ROOT/'rag';out.mkdir(parents=True,exist_ok=True);f=out/'판례위키.db';tmp=out/'판례위키.tmp'
    if tmp.exists(): tmp.unlink()
    db=sqlite3.connect(tmp);q=db.execute
    for s in ('meta(k TEXT PRIMARY KEY,v TEXT)','cases(id TEXT PRIMARY KEY,no TEXT,cite TEXT,name TEXT,date TEXT,en INTEGER,result TEXT,gazette TEXT,seq TEXT,status TEXT,changed_by TEXT,draft TEXT,summary TEXT,issues TEXT,gist TEXT,url TEXT)',
      'stubs(no TEXT PRIMARY KEY,court TEXT,date TEXT,status TEXT,changed_by TEXT)','case_numbers(no TEXT,case_id TEXT)','statutes(case_id TEXT,law TEXT,article TEXT)','citations(case_id TEXT,cited_no TEXT,cited_date TEXT,court TEXT)',
      'doctrines(title TEXT PRIMARY KEY,field TEXT,question TEXT,text TEXT)','doctrine_cases(title TEXT,case_id TEXT)','changes(old_no TEXT,by_no TEXT,title TEXT,scope TEXT)',
      'chunks(rowid INTEGER PRIMARY KEY,case_id TEXT,title TEXT,section TEXT,opinion TEXT,ai INTEGER,text TEXT)'): q('CREATE TABLE '+s)
    q("CREATE VIRTUAL TABLE fts USING fts5(bi,content='',tokenize='unicode61')")
    api=B.load();git=U.sources();n=0;J=open(out/'chunks.jsonl','w',encoding='utf-8') if '--jsonl' in sys.argv else None
    def add(cid,title,section,text,op='',ai=0,head=''):
        nonlocal n
        if not text.strip(): return
        n+=1;q('INSERT INTO chunks VALUES(?,?,?,?,?,?,?)',(n,cid,title,section,op,ai,text));q('INSERT INTO fts(rowid,bi) VALUES(?,?)',(n,bigrams_all(head+' '+text)))
        if J: J.write(json.dumps(dict(id=n,case=cid,title=title,section=section,opinion=op,ai=ai,text=text),ensure_ascii=False)+'\n')
    nc=0
    for p in sorted((W/'판례').glob('*.md')):
        t=p.read_text('utf-8');m=fm(t);no=m['사건번호'];by=','.join(links(m.get('변경판례')))
        if m.get('stub')=='true':
            q('INSERT OR REPLACE INTO stubs VALUES(?,?,?,?,?)',(no,m.get('법원',''),m.get('선고일자',''),m.get('status',''),by));continue
        cid=p.stem;d=m['선고일자'];en=int(m.get('재판부')=='전원합의체');y,mo,dd=map(int,d.split('-'))
        cite=f"대법원 {y}. {mo}. {dd}. {'자' if m.get('판결유형')=='결정' else '선고'} {no} {'전원합의체 ' if en else ''}{m.get('판결유형','판결')}"
        if cid in api: x=api[cid];iss,gist,body=B.clean(x['판시사항']),B.clean(x['판결요지']),B.clean(x['판례내용']);draft=''
        elif cid in git: x=git[cid];iss,gist,body=x['issues'],x['gist'],x['body'];draft='AI초안(검토 전)'
        else: iss,gist,body=sec(t,'판시사항'),sec(t,'판결요지'),'';draft=''
        gist='' if gist=='(없음)' else gist;nc+=1;name=m.get('사건명','')
        q('INSERT INTO cases VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(cid,no,cite,name,d,en,m.get('결론',''),m.get('공보',''),m.get('판례정보일련번호',''),m.get('status',''),by,draft,plain(sec(t,'한 줄 요약')),iss,gist,'https://www.law.go.kr/LSW/precInfoP.do?precSeq='+m.get('판례정보일련번호','')))
        for z in dict.fromkeys([no]+re.findall(r'\d{2,4}[가-힣]{1,3}\d+',str(m.get('병합사건','')))): q('INSERT INTO case_numbers VALUES(?,?)',(z,cid))
        for z in links(m.get('참조조문')):
            z=z.split('/')
            if len(z)==3: q('INSERT INTO statutes VALUES(?,?,?)',(cid,z[1],z[2]))
        C={}
        for z in CASE.finditer(body+'\n'+sec(t,'참조판례')):
            for w in nums(z[5]): C[w]=(f'{z[2]}-{int(z[3]):02}-{int(z[4]):02}',z[1])
        for w,(dt,ct) in C.items():
            if w!=no: q('INSERT INTO citations VALUES(?,?,?,?)',(cid,w,dt,ct))
        for z in [z for z in re.split(r'\n\s*(?=\[\d+\]|[가-하]\.\s)',iss) if z.strip()]: add(cid,name,'판시사항',z,head=name)
        for o,z in seg(gist,en):
            for w in cut(z): add(cid,name,'판결요지',w,o,head=name)
        k=re.search(r'[【\[]\s*이\s*유\s*[】\]]',body)
        for o,z in seg(body[k.end():] if k else body,en):
            for w in cut(z): add(cid,name,'판결이유',w,o,head=name)
        ai=plain('\n'.join([sec(t,'한 줄 요약')]+[l for l in sec(t,'쟁점과 판단').split('\n') if '**쟁점**' in l or '**판단**' in l]))
        for w in cut(ai): add(cid,name,'AI 정리',w,ai=1,head=name)
    nd=0
    for p in sorted((W/'법리').glob('*/*.md')):
        t=p.read_text('utf-8');m=fm(t);title=p.stem;cur=sec(t,'현재 법리');rule=re.sub(r'\[\^([^\]]+)\]',r' (\1)',plain(cur));qn=plain(sec(t,'한 줄 정의'));nd+=1
        q('INSERT INTO doctrines VALUES(?,?,?,?)',(title,p.parent.name,qn,rule))
        for c in dict.fromkeys(re.findall(r'\[\^([^\]]+)\]',cur)): q('INSERT INTO doctrine_cases VALUES(?,?)',(title,c))
        add('',title,'법리',qn+'\n'+rule,ai=1,head=title+' '+' '.join(m['aliases'] if isinstance(m.get('aliases'),list) else []))
        for l in sec(t,'판례 변경 이력').split('\n'):
            z=[x.strip() for x in l.strip('|').split('|')] if l.startswith('| [[') else []
            if len(z)>2:
                for o in links(z[1]):
                    for b in links(z[0]): q('INSERT INTO changes VALUES(?,?,?,?)',(o,b,title,plain(z[2])))
    for s in ('statutes(law,article)','statutes(case_id)','citations(cited_no)','citations(case_id)','case_numbers(no)','chunks(case_id)','doctrine_cases(title)','doctrine_cases(case_id)','changes(old_no)'): q(f"CREATE INDEX i_{re.sub(r'[^a-z_]','_',s)} ON {s}")
    import datetime
    I=sorted(map(int,B.ISSUES))
    for k,v in dict(built=datetime.date.today().isoformat(),cases=nc,doctrines=nd,chunks=n,range=f"판례공보 제{I[0]}~{I[-1]}호 민사, 2016~2025년 선고 공보 미수록 대법원 민사, 2003년 이전 선고 인용판례 일부").items(): q('INSERT INTO meta VALUES(?,?)',(k,str(v)))
    db.commit();q("INSERT INTO fts(fts) VALUES('optimize')");db.commit();q('VACUUM');db.close();tmp.replace(f)
    if J: J.close()
    shutil.copy(ROOT/'scripts'/'legal_rag.py',out)
    print(f'판례 {nc} 법리 {nd} 조각 {n:,} · {f.stat().st_size/1048576:.0f}MB')
if __name__=='__main__': main()
