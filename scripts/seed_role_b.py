"""Explicit local sample seeding; never modifies Work24 postings or A recommendations."""
import json
from datetime import timedelta
from app.role_b_db import transaction
from app.role_b_config import today_kst, setting

REQUIRED = [
    {"doc_type": "resume", "rule": {}},
    {"doc_type": "graduation_expected", "rule": {"issued_within_months": 3}},
    {"doc_type": "english_score", "rule": {"any_of": [{"test": "TOEIC", "min": 700}]}},
    {"doc_type": "english_speaking", "rule": {"any_of": [{"test": "OPIc", "min": "IM2"}, {"test": "TOEIC_SPEAKING", "min": "IM3"}]}},
    {"doc_type": "certificate", "rule": {"name": "정보처리기사 자격증 사본"}},
    {"doc_type": "portfolio", "rule": {}},
    {"doc_type": "other", "rule": {"text": "건강검진서"}},
]

def main():
    if setting("B_DEMO_MODE", "1") != "1" or setting("DB_HOST", "127.0.0.1") not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("샘플 데이터는 로컬 데모 DB에서만 생성할 수 있습니다.")
    email = setting("B_DEMO_USER_EMAIL", "role-b-demo@example.invalid")
    with transaction() as cur:
        cur.execute("""INSERT INTO users(email,name) VALUES (%s,%s) ON DUPLICATE KEY UPDATE id=id""",
                    (email, "Role B 시연 사용자"))
        cur.execute("""INSERT INTO postings(source,source_id,org_name,title,deadline,required_docs,source_url,raw_json)
                       VALUES ('sample',990000001,%s,%s,%s,%s,%s,'{}')
                       ON DUPLICATE KEY UPDATE id=id""",
                    ("스펙박스 시연 기업", "개발자 채용 (가상 공고)", today_kst()+timedelta(days=3),
                     json.dumps(REQUIRED, ensure_ascii=False), None))
        cur.execute("SELECT id FROM postings WHERE source='sample' AND source_id=990000001")
        posting_id = cur.fetchone()["id"]
        blank_rules = [
            {"doc_type": "transcript", "rule": {}},
            {"doc_type": "english_score", "rule": {}},
            {"doc_type": "english_speaking", "rule": {}},
            {"doc_type": "certificate", "rule": {}},
            {"doc_type": "other", "rule": {}},
        ]
        cur.execute("""INSERT INTO postings(source,source_id,org_name,title,deadline,required_docs,source_url,raw_json)
                       VALUES ('sample',990000002,%s,%s,%s,%s,%s,'{}')
                       ON DUPLICATE KEY UPDATE id=id""",
                    ("스펙박스 시연 기업", "조건 직접 설정 연습 (가상 공고)", today_kst()+timedelta(days=7),
                     json.dumps(blank_rules, ensure_ascii=False), None))
    print(f"샘플 준비 완료: http://127.0.0.1:8000/role-b/postings/{posting_id}")
    print("조건 직접 설정 연습 공고도 지원 관리 목록에서 확인할 수 있습니다.")

if __name__ == "__main__":
    main()
