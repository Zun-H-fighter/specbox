"""공고 정규화·제출서류 후보 추출 (순수 함수 — 네트워크·DB·환경변수 없이 동작).

API 호출은 collector/fetch.py, 여기서는 dict → dict 변환만 한다.
"""
import json
import re
from datetime import date, datetime

from collector.keywords import KEYWORD_DICT


# ---------------------------------------------------------------- 정규화

def clean_text(s: str | None) -> str | None:  # 공고문·체크리스트 원문 정리
    if not s:
        return None
    s = s.replace("\r\n", "\n").replace("\r", "\n")  # 줄바꿈 통일
    s = re.sub(r"^0 ", "• ", s, flags=re.M)          # 줄 머리 0 → •
    s = re.sub(r"\n{3,}", "\n\n", s)                  # 빈 줄 여러 개를 한 줄로
    s = s.strip()
    return s or None


def parse_ymd(s: str | None) -> date | None:
    """응답의 "20261201"(YYYYMMDD) → date. 요청 파라미터는 YYYY-MM-DD라 헷갈리기 쉽다.

    YYYYMMDD가 아니거나 없는 날짜(20261232)는 None.
    """
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y%m%d").date()
    except ValueError:
        return None


def to_posting(item: dict) -> dict:
    """API 응답 한 건 → postings 컬럼 dict (매핑은 docs/SPEC.md 3-2절).

    source='alio', source_id=recrutPblntSn (UNIQUE(source, source_id)가 중복 방지).
    files의 type: A 공고문 / B 입사지원서 / C 직무기술서 / Z 기타.
    """
    files = [
        {"name": f.get("atchFileNm"), "type": f.get("atchFileType"), "url": f.get("url")}
        for f in (item.get("files") or [])
    ]
    return {
        "source": "alio",
        "source_id": item["recrutPblntSn"],          # 없으면 KeyError → 일부러 죽게
        "org_name": item.get("instNm"),
        "title": item.get("recrutPbancTtl"),
        "source_url": item.get("srcUrl"),
        "opened_on": parse_ymd(item.get("pbancBgngYmd")),
        "deadline": parse_ymd(item.get("pbancEndYmd")),
        "headcount": item.get("recrutNope"),
        "ncs_codes": item.get("ncsCdLst"),
        "ncs_names": item.get("ncsCdNmLst"),
        "region_codes": item.get("workRgnLst"),
        "edu_codes": item.get("acbgCondLst"),
        "hire_type_codes": item.get("hireTypeLst"),
        "recrut_se": item.get("recrutSe"),
        "qualification_raw": clean_text(item.get("aplyQlfcCn")),
        "preference_raw": clean_text(item.get("prefCn")),
        "preference_tags": item.get("prefCondCn"),
        "process_raw": clean_text(item.get("scrnprcdrMthdExpln")),
        "files": json.dumps(files, ensure_ascii=False),
        "raw_json": json.dumps(item, ensure_ascii=False),
    }


# ---------------------------------------------------------------- 제출서류 후보 추출

# 체크리스트 "자동 후보". 공고문(HWP) 안의 진짜 제출서류 목록은 사용자가 보정한다.
# doc_type은 documents.doc_type ENUM 값만 쓴다 (SPEC 3-4절).
DOC_RULES = [
    # (doc_type, 정규식) — 위에서부터 먼저 맞는 것
    ("graduation_expected", r"졸업\s*\(?\s*예정"),
    ("graduation", r"졸업\S*\s*증명"),
    ("transcript", r"성적\s*증명"),
    ("english_speaking", r"OPIc|오픽|토익\s*스피킹|TOEIC\s*Speaking|토스"),
    ("english_score", r"TOEIC|토익|TOEFL|토플|TEPS|텝스"),
]

DOC_LABELS = {
    "graduation_expected": "졸업(예정)증명서",
    "graduation": "졸업증명서",
    "transcript": "성적증명서",
    "english_speaking": "어학 말하기 성적표",
    "english_score": "어학 성적표",
}
CERT_PATTERN = r"[가-힣]+(?:기사|산업기사|기능사|기능장|기술사)"


def find_line(text: str, pattern: str) -> str | None:
    """text를 줄로 나눠 pattern이 들어 있는 첫 줄을 strip해서 반환."""
    for line in text.splitlines():
        if re.search(pattern, line, re.I):
            return line.strip()
    return None


def make_doc(doc_type, label, evidence, rule=None, optional=False) -> dict:
    return {"doc_type": doc_type, "label": label, "rule": rule or {},
            "optional": optional, "evidence": evidence}


def extract_required_docs(posting: dict) -> list[dict]:
    qual = posting.get("qualification_raw") or ""
    pref = posting.get("preference_raw") or ""
    proc = posting.get("process_raw") or ""
    docs = []

    # 자격증: 괄호 덩어리 지우고 findall, 순서 유지 중복 제거
    no_brackets = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", qual)
    cert_names = list(dict.fromkeys(re.findall(CERT_PATTERN, no_brackets)))
    if cert_names:
        docs.append(make_doc(
            "certificate", "국가기술자격증 사본 (택1)",
            find_line(qual, re.escape(cert_names[0])),
            rule={"any_of_names": cert_names},
        ))

    # 졸업/성적/어학: 응시자격 + 전형방법에서 찾기
    text = qual + "\n" + proc
    for doc_type, pattern in DOC_RULES:
        if doc_type == "graduation" and any(d["doc_type"] == "graduation_expected" for d in docs):
            continue  # 졸업(예정)증명서가 두 규칙에 다 걸리는 것 방지
        if re.search(pattern, text, re.I):
            docs.append(make_doc(doc_type, DOC_LABELS[doc_type], find_line(text, pattern)))

    # 경력증명서
    if "경력증명서" in qual:
        docs.append(make_doc("other", "경력증명서", find_line(qual, "경력증명서"),
                             rule={"text": "경력증명서"}))

    # 취업지원대상자 증명서 (optional)
    if "취업지원대상자" in pref:
        docs.append(make_doc("other", "취업지원대상자 증명서 (해당자)",
                             find_line(pref, "취업지원대상자"),
                             rule={"text": "취업지원대상자 증명서"}, optional=True))

    return docs


# ---------------------------------------------------------------- 키워드

MAX_KEYWORDS = 8
MAX_CERT_KEYWORDS = 3   # 자격증이 13개여도 칩이 자격증으로만 차지 않게
_KW_PATTERNS = [(name, re.compile(f"(?<![A-Za-z]){pat or re.escape(name)}(?![A-Za-z])", re.I))
                for name, pat in KEYWORD_DICT]


def extract_keywords(posting: dict) -> list[str]:
    """추천·화면용 키워드 최대 8개. 순서: 자격증(최대 3) → 사전 매칭 → NCS 직무명.

    사전은 제목·응시자격·전형방법에서만 찾는다. 우대사항(preference_*)은 취업지원대상자·장애인 같은
    사회형평 목록이라 보지 않는다(SPEC 2절).
    """
    qual = posting.get("qualification_raw") or ""
    text = "\n".join([posting.get("title") or "", qual, posting.get("process_raw") or ""])
    no_brackets = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", qual)  # extract_required_docs와 같은 전처리

    found: list[str] = list(dict.fromkeys(re.findall(CERT_PATTERN, no_brackets)))[:MAX_CERT_KEYWORDS]
    found += [name for name, rx in _KW_PATTERNS if rx.search(text)]
    found += [n.strip() for n in (posting.get("ncs_names") or "").split(",") if n.strip()]  # 직무가 많은 공고에서 사전 매칭을 밀어내지 않게 마지막
    return list(dict.fromkeys(found))[:MAX_KEYWORDS]
