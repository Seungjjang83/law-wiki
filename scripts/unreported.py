"""공보 미수록 민사 판례(raw/git)와 AI 초안(drafts)을 읽는다. CLAUDE.md 1절·6.1a 참조.
원자료: 공개 저장소 legalize-kr/precedent-kr 의 판례 파일을 그대로 복사한 raw/git/{판례일련번호}.md (불변).
build_pages.py와 draft_llm.py가 불러 쓴다. 공보 수록분(raw/api)이 있으면 언제나 그쪽이 우선한다.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw" / "git"
ANON = ROOT / "raw" / "git_anon"      # 개인 이름이 남아 있던 옛 판결을 비식별 처리한 사본(이름 → A, B, C …)
DRAFTS = ROOT / "drafts"


def raw_files():
    return [*RAW.glob("*.md"), *ANON.glob("*.md")]


def sec(t, n):
    m = re.search(r"^## " + n + r"\s*\n(.*?)(?=^## |\Z)", t, re.S | re.M)
    return m[1].strip() if m else ""


def nums(s):
    p = [x.strip() for x in re.split(r"[,·]", re.sub(r"\([^)]*\)", "", s)) if x.strip()]
    pre = re.match(r"\d+[가-힣]+", p[0])[0]
    return [x if re.match(r"\d+[가-힣]", x) else pre + x for x in p]


GA = "가나다라마바사아자차카타파하"


def ganada(t):
    """옛 판결의 '가. ... 나. ...' 번호 -> [(가, ..), (나, ..)]. 가부터 차례로 이어지고 둘 이상일 때만 인정한다."""
    out, pos = [], 0
    for g in GA:
        x = re.compile(r"(?<=[\s/)])(" + g + r")\.\s*").search(t, pos) if out else re.match(r"\s*(가)\.\s*", t)
        if not x and g == "나":
            x = re.compile(r"(?<![하거])(나)\.\s").search(t, pos)
        if not x:
            break
        out.append(x)
        pos = x.end()
    if len(out) < 2:
        return []
    return [(x[1], t[x.end():(out[i + 1].start() if i + 1 < len(out) else len(t))].strip(" /\n")) for i, x in enumerate(out)]


OLD = "2004-01-01"      # 이 날 전에 선고된 판례는 공보 자동 수집(제196호, 2004-02-15 이후)이 닿지 않는다


def groups(t):
    """[1] ... [2] ... -> {1: .., 2: ..}. 번호가 없으면 {0: 전체}"""
    p = re.split(r"(?:^|\n|/)\s*((?:\[\d+\]\s*)+)", t)
    if len(p) < 3:
        return {i: v for i, (_, v) in enumerate(ganada(t), 1)} or {0: t.strip()}
    g = {}
    for k, v in zip(p[1::2], p[2::2]):
        for n in re.findall(r"\d+", k):
            g[int(n)] = v.strip(" /\n")
    return g


def fullbench(date, body):
    """옛 판결은 끝에 '대법원장' 표시 없이 대법관 이름만 나열한다. 8명 이상이면 전원합의체로 본다."""
    t = re.sub(r"\s+", " ", body)[-260:]
    k = max(t.rfind("대법관"), t.rfind("대법원판사"))
    return date < OLD and k >= 0 and len(re.findall(r"[가-힣]{2,4}", re.sub(r"\([^)]*\)", "", t[k:]))) >= 9


def load(f):
    t = f.read_text("utf-8")
    fm = dict(re.findall(r"^(\S+?): '?(.*?)'?$", t.split("---")[1], re.M))
    body, ns = sec(t, "판례내용"), nums(fm["사건번호"])
    o = re.search(r"[【\[]주 *문[】\]](.*?)[【\[]이 *유", body, re.S) or re.search(r"【주 *문】(.*?)【", body, re.S)
    return dict(id=ns[0], nos=ns, seq=fm["판례일련번호"], name=fm["사건명"], date=fm["선고일자"], url=fm["출처"],
                kind="결정" if re.match(r"\d+(?:마|그|모|스|으|카기|카담|카확)\d", ns[0]) else "판결",
                en="대법원장" in body[-400:] or fullbench(fm["선고일자"], body), issues=sec(t, "판시사항"), gist=sec(t, "판결요지"),
                st_raw=sec(t, "참조조문"), ref_raw=sec(t, "참조판례"), body=body,
                order=re.sub(r"\s+", " ", o[1]).strip() if o else "", file=f)


def concl(c):
    j = c["order"]
    ap = "재항고" if "재항고" in j else "특별항고" if "특별항고" in j else "상고"
    if "파기" in j:
        part = re.search(r"중 .{0,200}?파기|부분을? .{0,20}파기|나머지 상고|각 상고를? .{0,5}기각", j)
        return ("일부 " if part else "") + "파기" + ("환송" if "환송" in j else "이송" if "이송" in j else "자판")
    return ap + "기각" if "기각" in j else ap + "각하" if "각하" in j else "이송" if "이송" in j else "소송종료" if "종료" in j else "미분류"


def sources():
    """사건번호 -> 원자료. 같은 사건이 두 번 등록되어 있으면 일련번호가 큰 것을 쓴다."""
    out = {}
    for f in sorted(raw_files(), key=lambda f: int(f.stem)):
        c = load(f)
        out[c["id"]] = c
    return out


def draft(no):
    f = DRAFTS / f"{no}.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else None


def record(c):
    """build_pages.py가 쓰는 API 필드 이름으로 바꾼다(값은 그대로)."""
    m = re.search(r"[【\[]원심(?:판결|결정)[】\]]\s*([^\n【]+)", c["body"])
    return {"판례정보일련번호": c["seq"], "사건명": c["name"], "사건번호": ", ".join(c["nos"]), "법원명": "대법원",
            "선고일자": c["date"].replace("-", ""), "사건종류명": "민사", "판결유형": c["kind"],
            "판시사항": c["issues"], "판결요지": c["gist"], "참조조문": c["st_raw"], "참조판례": c["ref_raw"],
            "판례내용": c["body"], "main": c["id"], "merged": c["nos"][1:], "seq": c["seq"],
            "src": c["file"].relative_to(ROOT).as_posix(), "원심": m[1].strip() if m else "",
            "전원합의체": c["en"], "미수록": True, "옛판례": c["date"] < OLD, "비식별": c["file"].parent == ANON, "url": c["url"]}


def case(c):
    """CASES 항목. 초안이 없으면 '미작성'으로 둔다."""
    one = lambda s: re.sub(r"\s+", " ", str(s)).strip()
    r = draft(c["id"])
    base = dict(결론=concl(c), 미수록=True)
    if not r or not r.get("draft"):
        return dict(base, 요약="미작성", 개요="미작성", 쟁점=[], 원심="미작성", 작성상태="미작성", 모델="")
    d = r["draft"]
    ga = [] if re.search(r"\[\d+\]", c["issues"]) else ganada(c["issues"])
    lab = lambda n: f"{ga[int(n) - 1][0]}." if n.isdigit() and 0 < int(n) <= len(ga) else f"[{n}]"
    return dict(base, 요약=one(d["한줄요약"]), 개요=one(d["사안의개요"]),
                쟁점=[(lab(re.sub(r"[^0-9]", "", str(x["번호"]))), one(x["쟁점"]), one(x["판단"]), None) for x in d["쟁점"]],
                근거=[one(x["근거"]).strip("“”\"") for x in d["쟁점"]],
                원심=f"수긍한 부분: {one(d['수긍'])}\n- 배척한 부분: {one(d['배척'])}",
                작성상태="AI초안" if r["status"] == "통과" else "AI초안(확인필요)", 모델=r["model"], 문제=r.get("problems") or [])
