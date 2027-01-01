"""
공보 미수록 판례(raw/git)의 AI 초안을 PC에 로그인된 Codex CLI(ChatGPT 요금제의 GPT)로 작성한다. API 키가 필요 없다.
지시문과 원문 대조는 draft_llm.py와 같다. 초안이 있는 판례는 건너뛰므로 중단 후 같은 명령으로 이어서 할 수 있다.

  python scripts/draft_codex.py --year 2020 --limit 2     # 시험
  python scripts/draft_codex.py --year 2020               # 나머지 전부

  --workers 동시 작업 수(기본 2)  --model 모델ID(없으면 Codex에 설정된 모델)  --codex codex 실행 파일 경로
raw/git의 공개 판례만 보낸다. Codex는 빈 임시 폴더에서 읽기 전용으로 실행한다.
"""
import argparse,datetime,json,os,re,shutil,subprocess,sys,tempfile,threading,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
sys.dont_write_bytecode=True;sys.path.insert(0,str(Path(__file__).resolve().parent))
import draft_llm as L
for s in (sys.stdout,sys.stderr):
    if hasattr(s,'reconfigure'): s.reconfigure(errors='replace')
class Stop(Exception): pass
LIMIT=re.compile(r'usage limit|hit your .{0,20}limit|quota|rate.?limit.{0,40}reached|out of credits|try again (?:at|in)',re.I)
LOGIN=re.compile(r'not logged in|codex login|401 unauthorized|token (?:is )?expired|refresh token',re.I)
OPT=['--ephemeral']   # 예전 버전에 없으면 뺀다

def find(p):
    if p: return p if Path(p).exists() else shutil.which(p)
    for n in ('codex.cmd','codex.exe','codex'):
        if shutil.which(n): return shutil.which(n)
    for v,g in (('APPDATA','npm/codex.cmd'),('LOCALAPPDATA','Programs/**/codex.exe'),('LOCALAPPDATA','OpenAI/**/codex.exe'),('USERPROFILE','.codex/**/codex.exe'),('USERPROFILE','.vscode/extensions/openai.chatgpt*/bin/**/codex.exe')):
        b=os.environ.get(v)
        if b and Path(b).exists():
            f=sorted(Path(b).glob(g),key=lambda x:x.stat().st_mtime)
            if f: return str(f[-1])

def configured():
    f=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex')/'config.toml'
    m=re.search(r'^\s*model\s*=\s*["\']([^"\']+)',f.read_text('utf-8','replace').split('\n[')[0],re.M) if f.exists() else None
    return m[1] if m else ''

def ask(a,prompt,timeout=900):
    """Codex에 한 번 묻고 (마지막 답, 모델 이름)을 돌려준다"""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        out=Path(t)/'answer.txt';work=Path(t)/'work';work.mkdir()
        while True:
            cmd=[a.codex,'exec','--skip-git-repo-check','--sandbox','read-only','--color','never',*OPT,'-C',str(work),'-o',str(out),*(['-m',a.model] if a.model else []),'-']
            try: r=subprocess.run(cmd,input=prompt.encode('utf-8'),capture_output=True,timeout=timeout,cwd=work)
            except subprocess.TimeoutExpired: raise RuntimeError(f'{timeout}초 안에 답이 끝나지 않음')
            e=r.stderr.decode('utf-8','replace')
            if r.returncode and OPT and "unexpected argument '--ephemeral'" in e: OPT.clear();continue
            break
        s=out.read_text('utf-8','replace') if out.exists() else ''
        if r.returncode or not s.strip():
            # 지시문이 되풀이되어 나올 수 있으므로 끝부분의 오류 줄만 본다
            x='\n'.join([l for l in (e+'\n'+r.stdout.decode('utf-8','replace')).splitlines() if re.search(r'error|limit|login|denied|not ',l,re.I)][-6:])[-700:] or e[-500:]
            if LOGIN.search(x): raise Stop('Codex 로그인이 필요합니다. 터미널에서 codex login 을 실행한 뒤 다시 하십시오.\n  '+x)
            if LIMIT.search(x): raise Stop('ChatGPT 요금제의 Codex 사용 한도에 도달했습니다. 한도가 풀린 뒤 같은 명령을 다시 실행하면 이어서 합니다.\n  '+x)
            raise RuntimeError('Codex 오류: '+x)
        m=re.search(r'^model:\s*(\S+)',e[:3000],re.M)
        return s,(m[1] if m else a.model or configured() or 'gpt(모델명 미확인)')

def one(a,c):
    base='도구나 명령을 쓰지 말고, 파일을 읽거나 만들지 말고, 아래 내용만으로 바로 답하십시오.\n\n'+L.RULE+'\n[판례]\n'+L.source(c);q=base;best=None
    for _ in range(2):
        s,model=ask(a,q)
        try: d=L.fix(c,L.parse(s));P=L.check(c,d)
        except ValueError as e: d=None;P=['응답 해석 실패: '+str(e)[:80]]
        if d and (best is None or len(P)<len(best[1])): best=(d,P,model)
        if not P: break
        q=base+(('\n\n[앞서 쓴 답]\n'+s) if d else '')+'\n\n원문 대조에서 다음 문제가 나왔습니다. 원문을 다시 확인해 고친 전체 JSON만 출력하십시오.\n- '+'\n- '.join(P)
    if not best: raise RuntimeError(P[0])
    d,P,model=best
    r=dict(case=c['id'],model=model+' (Codex CLI)',created=datetime.datetime.now().isoformat(timespec='seconds'),status='확인필요' if P else '통과',problems=P,draft=d)
    L.D.mkdir(exist_ok=True);t=L.D/f"{c['id']}.tmp";t.write_text(json.dumps(r,ensure_ascii=False,indent=1),'utf-8');t.replace(L.D/f"{c['id']}.json");return r

def main():
    p=argparse.ArgumentParser(formatter_class=argparse.RawDescriptionHelpFormatter,description=__doc__)
    p.add_argument('--year',nargs='*');p.add_argument('--case',nargs='*');p.add_argument('--limit',type=int);p.add_argument('--workers',type=int,default=2);p.add_argument('--model');p.add_argument('--codex');a=p.parse_args()
    a.codex=find(a.codex)
    if not a.codex: sys.exit('Codex를 찾지 못했습니다. 터미널에서 npm install -g @openai/codex 로 설치하고 codex login 을 한 번 하십시오.\n이미 설치했다면 --codex "실행 파일 경로"를 붙이십시오.')
    F=L.found();todo=[c for c in L.cases() if (not a.year or c['date'][:4] in a.year) and (not a.case or c['id'] in a.case) and c['id'] not in F]
    todo.sort(key=lambda c:len(c['body']));print(f'남은 판례 {len(todo)}건 · Codex: {a.codex}')
    if a.limit: todo=todo[:a.limit]
    if not todo: print('새로 작성할 판례가 없습니다.');return
    print('연결 확인 중...',flush=True)
    try: print('연결 정상 · 모델',ask(a,'"확인"이라고만 답하십시오.',180)[1],flush=True)
    except (Stop,RuntimeError,OSError) as e: sys.exit(f'연결하지 못했습니다. {e}')
    st=threading.Event();n={'통과':0,'확인필요':0,'실패':0};why='';t0=time.time()
    def work(c):
        if st.is_set(): return None
        try: return one(a,c)
        except Stop: st.set();raise
    with ThreadPoolExecutor(max(1,a.workers)) as ex:
        fs={ex.submit(work,c):c for c in todo}
        try:
            for f in as_completed(fs):
                c=fs[f]
                try: r=f.result()
                except Stop as e: why=str(e);continue
                except Exception as e: n['실패']+=1;print('실패',c['id'],str(e)[:300],flush=True);continue
                if r: n[r['status']]+=1;print(f"[{sum(n.values())}/{len(todo)}] {c['id']} {r['status']} "+'; '.join(r['problems'])[:150],flush=True)
        except KeyboardInterrupt: st.set();print('멈추는 중입니다. 진행 중인 작업만 마칩니다.',flush=True)
    if why: print('\n중단:',why)
    print(f"\n{n} · {time.time()-t0:.0f}초 · 남은 판례 {len(todo)-n['통과']-n['확인필요']}건\n초안은 {L.D} 에 저장했습니다.")
if __name__=='__main__': main()
