"""시연용 가상 공고 3건 추가(멱등). 제목에 [샘플]·(가상 공고)를 붙여 실제 공고와 구분한다. 실제 서류·개인정보 없음.

서류 후보의 근거(evidence)는 각 가상 공고 본문의 문장을 그대로 인용한다(실제 공고와 같은 방식).
- 김정보용: 클라우드 엔지니어(마감 3일 뒤 → 오늘 D-3 알림이 바로 발송 대상) — 서류 상태가 섞여 나온다(자격증 준비됨, 영어·포트폴리오 없음)
- 박경영용: 경영지원 신입(마감 6일 뒤) — 컴활·TOEIC이 이미 있어 대부분 '준비됨'
- 김정보용: 데이터 분석가 인턴(마감 9일 뒤) — 졸업예정증명서 재발급·OPIc 재응시가 나오는 공고(기존 수자원공사 샘플과 같은 패턴)
실행(AWS): infra/run-on.sh로 Web에서 `python -m scripts.seed_demo_extra`. 끝나면 recommend_batch를 큐에 넣는다.
"""
import json
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
PORTAL = "https://job.alio.go.kr/"       # 가상 공고라 원문이 없다 → 공공기관 채용정보 포털 첫 화면으로 연결


def _doc(doc_type: str, label: str, evidence: str, rule: dict | None = None, optional: bool = False) -> dict:
    """evidence는 반드시 해당 가상 공고의 본문(qualification_raw)에 있는 문장을 그대로 인용한다(실제 공고와 같은 방식)."""
    return {"doc_type": doc_type, "label": label, "rule": rule or {}, "optional": optional, "evidence": evidence}


def _posting(source_id, org, title, days, ncs, ncs_names, region, edu, keywords, lines, docs, today):
    """lines: 공고문 본문 줄들. docs: (doc_type, label, 근거 줄 번호, rule, optional) — 근거는 lines[번호]를 그대로 쓴다."""
    text = "\n".join(lines) + "\n(가상 공고 — 시연용)"
    return {"source_id": source_id, "org_name": org, "title": title, "deadline": today + timedelta(days=days),
            "ncs_codes": ncs, "ncs_names": ncs_names, "region_codes": region, "edu_codes": edu, "recrut_se": "R2010",
            "keywords": keywords, "qualification_raw": text,
            "required_docs": [_doc(t, label, lines[i], rule, opt) for t, label, i, rule, opt in docs]}


def build_rows(today: date) -> list[dict]:
    return [
        _posting(990000011, "스펙박스 시연 공사", "[샘플] 클라우드 엔지니어 신입 채용 (가상 공고)", 3, "R600020", "정보통신", "R3012", "R7010",
                 ["AWS", "Python", "정보처리기사", "클라우드"],
                 ["[응시자격] 학력 무관, 클라우드(AWS) 운영에 관심 있는 자",
                  "[제출서류] 이력서(자유 양식) 1부",
                  "[필수] 정보처리기사 자격증 사본",
                  "[어학] TOEIC 700점 이상 성적표(유효기간 내)",
                  "[우대] 포트폴리오(깃허브 링크 가능)"],
                 [("resume", "이력서", 1, None, False),
                  ("certificate", "정보처리기사", 2, {"any_of_names": ["정보처리기사"]}, False),
                  ("english_score", "어학 성적표(TOEIC 700 이상)", 3, {"any_of": [{"test": "TOEIC", "min": 700}]}, False),
                  ("portfolio", "포트폴리오(깃허브 링크 가능)", 4, None, True)], today),
        _posting(990000012, "스펙박스 시연 공단", "[샘플] 경영지원 신입 채용 (가상 공고)", 6, "R600002", "경영.회계.사무", "R3024", "R7050",
                 ["컴퓨터활용능력", "TOEIC", "사무"],
                 ["[응시자격] 전문대졸 이상",
                  "[제출서류] 이력서(자유 양식) 1부",
                  "[필수] 컴퓨터활용능력 1급 자격증 사본",
                  "[어학] TOEIC 700점 이상 성적표(유효기간 내)"],
                 [("resume", "이력서", 1, None, False),
                  ("certificate", "컴퓨터활용능력 1급", 2, {"any_of_names": ["컴퓨터활용능력 1급"]}, False),
                  ("english_score", "어학 성적표(TOEIC 700 이상)", 3, {"any_of": [{"test": "TOEIC", "min": 700}]}, False)], today),
        _posting(990000013, "스펙박스 시연 연구원", "[샘플] 데이터 분석가 인턴 채용 (가상 공고)", 9, "R600020", "정보통신", "R3012", "R7010",
                 ["Python", "데이터", "ADsP", "분석"],
                 ["[응시자격] 학력 무관, 졸업예정자 지원 가능",
                  "[제출서류] 이력서(자유 양식) 1부",
                  "[제출서류] 졸업(예정)증명서(발급일로부터 3개월 이내)",
                  "[어학] 영어 말하기 성적표 제출 — OPIc IM2 이상"],
                 [("resume", "이력서", 1, None, False),
                  ("graduation_expected", "졸업(예정)증명서", 2, {"issued_within_months": 3}, False),
                  ("english_speaking", "어학 말하기 성적표(OPIc IM2 이상)", 3, {"any_of": [{"test": "OPIc", "min": "IM2"}]}, False)], today),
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
