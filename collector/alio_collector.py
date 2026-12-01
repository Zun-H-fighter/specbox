"""
스펙박스 공고 수집기 (공공기관 채용정보 조회서비스, data.go.kr 15125273)

흐름: 목록 조회(페이지 반복) → 새 sn만 골라서 → (필요하면 상세 조회) → 정규화 → postings upsert
하루 트래픽 한도: 목록 1,000 / 상세 1,000  → 이미 DB에 있는 sn은 상세를 다시 부르지 않는다 (증분 수집)

TODO 번호 순서대로 채우면 됨. 막히면 번호로 물어보기.
"""
import os
import re
import json
import time
import sys # test 용
from pathlib import Path
from datetime import datetime

import requests
import pymysql
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

BASE = "https://apis.data.go.kr/1051000/recruitment"
KEY = os.environ["DATA_GO_KR_KEY"]          # 없으면 바로 KeyError로 죽는 게 맞음 (조용히 넘어가지 않게)

# 추천 대상 필터 (코드정의서 참조)
LIST_FILTER = {
    "ongoingYn": "Y",
    "ncsCdLst": "R600020",    # 정보통신
    "recrutSe": "R2010",      # 신입
    "replmprYn": "N",         # 대체인력 제외
}
PAGE_SIZE = 100               # 한 번에 많이 받아서 호출 수 줄이기


# ---------------------------------------------------------------- API 호출

def call(path: str, params: dict) -> dict:
    url = f"{BASE}/{path}"
    params = ({"serviceKey": KEY, "resultType": "json"} | params)
    for i in range(3):
        try:
            r = requests.get(url, params=params, timeout=10)
            break                                   # 성공 시 루프 탈출
        except requests.RequestException:
            if i == 2:
                raise
            time.sleep(2**i)                        # 1초, 2초 기다렸다 재시도

    r.raise_for_status()                            # 1단계: HTTP 상태 확인
    try:
        data = r.json()
    except ValueError:
        raise RuntimeError(f"JSON 아님: {r.text[:200]}") # 키 오류 시 XML로 올 때 있음
    if str(data.get("resultCode")) != "200":             # 2단계: body 안의 결과 코드
        raise RuntimeError(f"API error: {data.get('resultCode')}: {data.get('resultMsg')}")
    return data


def fetch_list_all() -> tuple[list[dict], int]:
    page , items, calls = 1, [], 0
    while True:
        data = call("list", {**LIST_FILTER, "numOfRows": PAGE_SIZE, "pageNo": page})
        calls += 1
        items += data["result"] or []
        if page * PAGE_SIZE >= data.get("totalCount", 0): break
        if page > 50: break # 안전장치: 50 이상이면 무한루프 의심
        page += 1
    return items, calls


def fetch_detail(sn: int) -> dict:
    return call("detail", {"sn": sn})["result"]


# ---------------------------------------------------------------- 정규화

def clean_text(s: str | None) -> str | None: # 공고문·체크리스트 원문 정리
    if not s:
        return None
    s = s.replace("\r\n", "\n").replace("\r", "\n") # 줄바꿈 통일
    s = re.sub(r"^0 ", "• ", s, flags=re.M) # 줄 머리 0 → •
    s = re.sub(r"\n{3,}", "\n\n", s) # 빈 줄 여러 개를 한줄로
    s = s.strip()
    return s or None


def parse_ymd(s: str | None): # "20261201" → date 객체 (응답은 YYYYMMDD, 요청은 YYYY-MM-DD 라서 헷갈리기 쉬움)
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y%m%d").date()
    except ValueError:              # YYYYMMDD가 아닌 값이 들어오는 경우가 있음 (예: 20261232) → None으로 처리
        return None


def to_posting(item: dict) -> dict:
    """
      매핑표는 팀 문서 참고. 핵심:
        source='alio', source_id=recrutPblntSn   (UNIQUE(source, source_id)가 중복 방지)
        org_name=instNm, title=recrutPbancTtl, source_url=srcUrl
        deadline=parse_ymd(pbancEndYmd), opened_on=parse_ymd(pbancBgngYmd)
        ncs_codes / region_codes / edu_codes / hire_type_codes = 코드 문자열 그대로 (쉼표 구분)
        ncs_names = ncsCdNmLst  (추천 임베딩 입력에 씀)
        qualification_raw=clean_text(aplyQlfcCn)
        preference_raw=clean_text(prefCn), preference_tags=prefCondCn
        process_raw=clean_text(scrnprcdrMthdExpln)
        headcount=recrutNope
        recrut_se=recrutSe, edu_codes=acbgCondLst, hire_type_codes=hireTypeLst, region_codes=workRgnLst
        files=json.dumps([{name: atchFileNm, type: atchFileType, url: url}, ...])
              # A 공고문 / B 입사지원서 / C 직무기술서 / Z 기타
        raw_json=json.dumps(item)      # 원문 통째로 보관 (나중에 필드 추가돼도 재파싱 가능)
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
# doc_type은 documents.doc_type ENUM 값만 쓴다 (팀 문서 '상태값' 표).
DOC_RULES = [
    # (doc_type, 정규식)  — 위에서부터 먼저 맞는 것. 고용24용 fetch_posting.py에서 옮겨 온 것
    ("graduation_expected", r"졸업\s*\(?\s*예정"),
    ("graduation", r"졸업\S*\s*증명"),
    ("transcript", r"성적\s*증명"),
    ("english_speaking", r"OPIc|오픽|토익\s*스피킹|TOEIC\s*Speaking|토스"),
    ("english_score", r"TOEIC|토익|TOEFL|토플|TEPS|텝스"),
    # TODO A-6: 아래 규칙 3개 추가
    #   - 자격증 이름 목록: r"[가-힣]+(?:기사|산업기사|기능사|기능장|기술사)" 를 findall 해서
    #       certificate 1개 항목으로 묶기 → rule {"any_of_names": [...]}, label "국가기술자격증 사본 (택1)"
    #       (sn=307319: 에너지관리기사, 공조냉동기계기사 … 13개 → 항목 1개)
    #   - "경력증명서" → other, rule {"text": "경력증명서"}
    #   - "취업지원대상자" (preference_raw) → other, optional=True, label "취업지원대상자 증명서 (해당자)"
]

DOC_LABELS = {
    "graduation_expected": "졸업(예정)증명서",
    "graduation": "졸업증명서",
    "transcript": "성적증명서",
    "english_speaking": "어학 말하기 성적표",
    "english_score": "어학 성적표",
}
CERT_PATTERN = r"[가-힣]+(?:기사|산업기사|기능사|기능장|기술사)"

def find_line(text: str, pattern: str) -> str | None: # text를 줄로 나눠서 keyword가 들어있는 첫 줄을 strip해서 반환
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

    # 자격증: 괄호 덩어리 지우고, findall, 순서 유지 중복 제거
    no_brackets = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", qual)
    cert_names = list(dict.fromkeys(re.findall(CERT_PATTERN, no_brackets))) # 중복 제거
    if cert_names:
        docs.append(make_doc(
            "certificate", "국가기술자격증 사본 (택1)",
            find_line(qual, re.escape(cert_names[0])),
            rule={"any_of_names": cert_names}
        ))

    # 졸업/성적/어학: 응시자격 + 전형방법에서 찾기
    text = qual + "\n" + proc
    for doc_type, pattern in DOC_RULES:
        if doc_type == "graduation" and any(d["doc_type"] == "graduation_expected" for d in docs):
            continue                # 졸업(예정)증명서가 두 규칙에 다 걸리는거 방지
        if re.search(pattern, text, re.I):
            docs.append(make_doc(doc_type, DOC_LABELS[doc_type], find_line(text, pattern)))

    # 경력 증명서
    if "경력증명서" in qual:
        docs.append(make_doc("other", "경력증명서", find_line(qual, "경력증명서"),
                             rule={"text": "경력증명서"}))

    # 취업지원대상자 증명서 (optional)
    if "취업지원대상자" in pref:
        docs.append(make_doc("other", "취업지원대상자 증명서 (해당자)", find_line(pref, "취업지원대상자"),
                             rule={"text": "취업지원대상자 증명서"}, optional=True))

    return docs
    
# ---------------------------------------------------------------- DB

def get_conn():
    return pymysql.connect(
        host=os.environ["DB_HOST"], port=int(os.environ.get("DB_PORT", 3306)),
        user=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"], charset="utf8mb4", autocommit=False,
    )


def known_source_ids(conn) -> set[int]:
    """
    TODO A-8: postings에서 source='alio'인 source_id 전부 set으로
      → 이미 있는 공고는 상세 호출 건너뛰기 (트래픽 한도 대비)
    """
    raise NotImplementedError


def upsert_posting(conn, p: dict):
    """
    TODO A-9: INSERT ... ON DUPLICATE KEY UPDATE (UNIQUE(source, source_id) 기준)
      - 마감일·제목·원문이 바뀌면 갱신, created_at은 유지
      - 두 번 돌려도 행 수가 안 늘어나는 걸 보고서에 캡처 (멱등성 증거)
    """
    raise NotImplementedError


# ---------------------------------------------------------------- main

def main():
    """
    TODO A-10: 전체 흐름 + 타이밍 로그
      t0 → fetch_list_all → known_source_ids로 신규/기존 나누기
         → (필요 시) 신규만 fetch_detail → to_posting → extract_required_docs → upsert
         → commit
      마지막에 한 줄 요약 출력:
        "[collector] list_calls=1 detail_calls=3 new=3 updated=4 elapsed=1.8s"
      이 로그가 나중에 Worker ASG 스케줄 스케일링 근거(배치 시간)로 들어감
    """
    raise NotImplementedError

"""
if __name__ == "__main__":
    main()
"""
if __name__ == "__main__" and "--offline" in sys.argv:   # import sys 필요
    item = json.load(open("samples/alio_detail.json", encoding="utf-8"))["result"]
    p = to_posting(item)
    print({k: (v[:60] if isinstance(v, str) else v) for k, v in p.items() if k != "raw_json"})
    print(json.dumps(extract_required_docs(p), ensure_ascii=False, indent=1))
    # test 용

if "--api" in sys.argv:
    items, calls = fetch_list_all()
    print(f"목록 {len(items)}건, 호출 {calls}회")
    d = fetch_detail(items[0]["recrutPblntSn"])
    print(d["instNm"], len(d["files"]), "개 첨부")
    # test 용