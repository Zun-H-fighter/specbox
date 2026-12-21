"""시연용 가상 공고 3건 추가(멱등). 제목에 [샘플]·(가상 공고)를 붙여 실제 공고와 구분한다. 실제 서류·개인정보 없음.

- 김정보용: 클라우드 엔지니어(마감 3일 뒤 → 오늘 D-3 알림이 바로 발송 대상) — 서류 상태가 섞여 나온다(자격증 준비됨, 영어·포트폴리오 없음)
- 박경영용: 경영지원 신입(마감 6일 뒤) — 컴활·TOEIC이 이미 있어 대부분 '준비됨'
- 김정보용: 데이터 분석가 인턴(마감 9일 뒤) — 졸업예정증명서 재발급·OPIc 재응시가 나오는 공고(기존 수자원공사 샘플과 같은 패턴)
실행(AWS): infra/run-on.sh로 Web에서 `python -m scripts.seed_demo_extra`. 끝나면 recommend_batch를 큐에 넣는다.
"""
import json
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
PORTAL = "https://job.alio.go.kr/"       # 가상 공고라 원문이 없다 → 공공기관 채용정보 포털 첫 화면으로 연결


def _doc(doc_type: str, label: str, rule: dict | None = None, optional: bool = False) -> dict:
    return {"doc_type": doc_type, "label": label, "rule": rule or {}, "optional": optional,
            "evidence": "(샘플) 시연용 가상 공고의 서류 조건"}


def build_rows(today: date) -> list[dict]:
    return [
        {"source_id": 990000011, "org_name": "스펙박스 시연 공사", "title": "[샘플] 클라우드 엔지니어 신입 채용 (가상 공고)",
         "deadline": today + timedelta(days=3), "ncs_codes": "R600020", "ncs_names": "정보통신",
         "region_codes": "R3012", "edu_codes": "R7010", "recrut_se": "R2010",
         "keywords": ["AWS", "Python", "정보처리기사", "클라우드"],
         "qualification_raw": "학력 무관. 클라우드(AWS) 운영 경험 또는 정보처리기사 소지자 우대. (가상 공고)",
         "required_docs": [_doc("resume", "이력서"),
                           _doc("certificate", "정보처리기사", {"any_of_names": ["정보처리기사"]}),
                           _doc("english_score", "어학 성적표(TOEIC 700 이상)", {"any_of": [{"test": "TOEIC", "min": 700}]}),
                           _doc("portfolio", "포트폴리오(깃허브 링크 가능)", optional=True)]},
        {"source_id": 990000012, "org_name": "스펙박스 시연 공단", "title": "[샘플] 경영지원 신입 채용 (가상 공고)",
         "deadline": today + timedelta(days=6), "ncs_codes": "R600002", "ncs_names": "경영.회계.사무",
         "region_codes": "R3024", "edu_codes": "R7050", "recrut_se": "R2010",
         "keywords": ["컴퓨터활용능력", "TOEIC", "사무"],
         "qualification_raw": "전문대졸 이상. 컴퓨터활용능력 1급 소지자 우대, TOEIC 700점 이상. (가상 공고)",
         "required_docs": [_doc("resume", "이력서"),
                           _doc("certificate", "컴퓨터활용능력 1급", {"any_of_names": ["컴퓨터활용능력 1급"]}),
                           _doc("english_score", "어학 성적표(TOEIC 700 이상)", {"any_of": [{"test": "TOEIC", "min": 700}]})]},
        {"source_id": 990000013, "org_name": "스펙박스 시연 연구원", "title": "[샘플] 데이터 분석가 인턴 채용 (가상 공고)",
         "deadline": today + timedelta(days=9), "ncs_codes": "R600020", "ncs_names": "정보통신",
         "region_codes": "R3012", "edu_codes": "R7010", "recrut_se": "R2010",
         "keywords": ["Python", "데이터", "ADsP", "분석"],
         "qualification_raw": "학력 무관. 졸업예정자 가능. 데이터분석준전문가(ADsP) 우대, 영어 말하기 성적 제출. (가상 공고)",
         "required_docs": [_doc("resume", "이력서"),
                           _doc("graduation_expected", "졸업(예정)증명서", {"issued_within_months": 3}),
                           _doc("english_speaking", "어학 말하기 성적표(OPIc IM2 이상)", {"any_of": [{"test": "OPIc", "min": "IM2"}]})]},
    ]


def main() -> None:
    from app.db import get_conn
    from common.jobs_queue import send_job
    today = datetime.now(KST).date()
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            for r in build_rows(today):
                cur.execute(
                    "INSERT INTO postings (source, source_id, org_name, title, source_url, opened_on, deadline, ncs_codes, ncs_names,"
                    " region_codes, edu_codes, recrut_se, qualification_raw, required_docs, keywords, raw_json) "
                    "VALUES ('sample', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '{}') "
                    "ON DUPLICATE KEY UPDATE org_name=VALUES(org_name), title=VALUES(title), deadline=VALUES(deadline),"
                    " ncs_codes=VALUES(ncs_codes), ncs_names=VALUES(ncs_names), region_codes=VALUES(region_codes),"
                    " edu_codes=VALUES(edu_codes), qualification_raw=VALUES(qualification_raw),"
                    " required_docs=VALUES(required_docs), keywords=VALUES(keywords)",
                    [r["source_id"], r["org_name"], r["title"], PORTAL, today - timedelta(days=2), r["deadline"], r["ncs_codes"],
                     r["ncs_names"], r["region_codes"], r["edu_codes"], r["recrut_se"], r["qualification_raw"],
                     json.dumps(r["required_docs"], ensure_ascii=False), json.dumps(r["keywords"], ensure_ascii=False)])
        conn.commit()
    finally:
        conn.close()
    send_job("recommend_batch", {"user_ids": None})
    print("시연용 가상 공고 3건 준비 완료, recommend_batch 요청함")


if __name__ == "__main__":
    main()
