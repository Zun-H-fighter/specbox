"""로컬 데모 데이터 시드: 데모 사용자 2명 + 가짜 서류 + samples/ 공고 2건(source='sample').

    python -m scripts.seed            # 없으면 넣고, 있으면 그대로 (여러 번 실행해도 같은 결과)
    python -m scripts.seed --reset    # 시드 데이터(사용자·서류·지원 건·샘플 공고)를 지우고 다시 넣기

가짜 서류만 쓴다. 주민등록번호 등 개인정보는 어떤 필드에도 넣지 않는다.
샘플 공고는 원본 마감일이 이미 지나서 마감일을 오늘 기준으로 옮기고, 제목에 [샘플]을 붙인다.
"""
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.db import get_conn
from worker.jobs import ingest, recommend

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
KST = timezone(timedelta(hours=9))

USERS = [
    {"email": "demo1@specbox.local", "name": "김정보", "major": "컴퓨터공학",
     "desired_fields": {"ncs": ["R600020"], "regions": ["R3012", "R3024"], "edu": "R7050"},
     "skills": ["정보처리기사", "Python", "AWS", "ADsP"]},
    {"email": "demo2@specbox.local", "name": "박경영", "major": "경영학",
     "desired_fields": {"ncs": ["R600002"], "regions": ["R3024"], "edu": "R7050"},
     "skills": ["컴퓨터활용능력", "TOEIC"]},
]


def fake_documents(today: date) -> dict[str, list[dict]]:
    """데모 시나리오용 가짜 서류. 재발급·재응시 상태를 보이려고 일부러 오래된 발급일·낮은 등급을 섞었다."""
    return {
        "demo1@specbox.local": [
            {"doc_type": "graduation_expected", "title": "졸업예정증명서", "issued_on": today - timedelta(days=150)},
            {"doc_type": "certificate", "title": "정보처리기사", "issued_on": date(2025, 6, 20)},
            {"doc_type": "english_speaking", "title": "OPIc", "score_value": "IM1",
             "expires_on": today + timedelta(days=200)},
            {"doc_type": "transcript", "title": "성적증명서", "issued_on": today - timedelta(days=20)},
        ],
        "demo2@specbox.local": [
            {"doc_type": "certificate", "title": "컴퓨터활용능력 1급", "issued_on": date(2024, 11, 5)},
            {"doc_type": "english_score", "title": "TOEIC", "score_value": "820",
             "expires_on": today + timedelta(days=400)},
        ],
    }


def sample_postings(today: date) -> list[dict]:
    """samples/ 응답 2건 → postings 행. 시설미화원(307319)은 추천에서 아래로 내려가는 오탐 사례."""
    detail = json.loads((SAMPLES / "alio_detail.json").read_text(encoding="utf-8"))["result"]
    listed = json.loads((SAMPLES / "alio_list.json").read_text(encoding="utf-8"))["result"]
    ai_intern = next(x for x in listed if x["recrutPblntSn"] == 307285)
    rows = []
    for item, days in ((ai_intern, 12), (detail, 9)):
        row = ingest.build_row(item)
        row["source"] = "sample"
        row["title"] = "[샘플] " + row["title"]
        row["deadline"] = today + timedelta(days=days)
        row["opened_on"] = today - timedelta(days=3)
        rows.append(row)
    # AI 인턴 공고는 데모용으로 서류 후보를 손으로 보강(졸업예정 3개월 이내, 말하기 성적 IM2 이상). 근거 문장은 sample 표시.
    docs = json.loads(rows[0]["required_docs"])
    docs += [
        {"doc_type": "graduation_expected", "label": "졸업(예정)증명서", "rule": {"issued_within_months": 3},
         "optional": False, "evidence": "(샘플) 데모용으로 손으로 추가한 후보"},
        {"doc_type": "english_speaking", "label": "어학 말하기 성적표",
         "rule": {"any_of": [{"test": "OPIc", "min": "IM2"}]}, "optional": False,
         "evidence": "(샘플) 데모용으로 손으로 추가한 후보"},
    ]
    rows[0]["required_docs"] = json.dumps(docs, ensure_ascii=False)
    return rows


def reset(cur) -> None:
    emails = [u["email"] for u in USERS]
    marks = ",".join(["%s"] * len(emails))
    cur.execute(f"SELECT id FROM users WHERE email IN ({marks})", emails)
    ids = [r["id"] for r in cur.fetchall()]
    if ids:
        m = ",".join(["%s"] * len(ids))
        cur.execute(f"DELETE n FROM notifications n WHERE n.user_id IN ({m})", ids)
        cur.execute(f"DELETE c FROM checklist_items c JOIN applications a ON a.id = c.application_id "
                    f"WHERE a.user_id IN ({m})", ids)
        for table in ("applications", "recommendations", "documents"):
            cur.execute(f"DELETE FROM {table} WHERE user_id IN ({m})", ids)
        cur.execute(f"DELETE FROM users WHERE id IN ({m})", ids)
    cur.execute("DELETE r FROM recommendations r JOIN postings p ON p.id = r.posting_id WHERE p.source = 'sample'")
    cur.execute("DELETE FROM postings WHERE source = 'sample'")


def main() -> None:
    today = datetime.now(KST).date()
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            if "--reset" in sys.argv:
                reset(cur)
            docs_by_email = fake_documents(today)
            for u in USERS:
                cur.execute(
                    "INSERT INTO users (email, name, major, desired_fields, skills) VALUES (%s,%s,%s,%s,%s) "
                    "ON DUPLICATE KEY UPDATE name=VALUES(name), major=VALUES(major), "
                    "desired_fields=VALUES(desired_fields), skills=VALUES(skills)",
                    [u["email"], u["name"], u["major"], json.dumps(u["desired_fields"]),
                     json.dumps(u["skills"], ensure_ascii=False)])
                cur.execute("SELECT id FROM users WHERE email=%s", [u["email"]])
                uid = cur.fetchone()["id"]
                cur.execute("SELECT COUNT(*) AS n FROM documents WHERE user_id=%s", [uid])
                if cur.fetchone()["n"] == 0:                      # 이미 있으면 서류를 다시 넣지 않는다(멱등)
                    for d in docs_by_email[u["email"]]:
                        cur.execute("INSERT INTO documents (user_id, doc_type, title, issued_on, expires_on, score_value) "
                                    "VALUES (%s,%s,%s,%s,%s,%s)",
                                    [uid, d["doc_type"], d["title"], d.get("issued_on"), d.get("expires_on"),
                                     d.get("score_value")])
            for row in sample_postings(today):
                ingest.upsert_detail(cur, row)
        conn.commit()
        recommend.handle({"user_ids": None}, conn, today=today)
        with conn.cursor() as cur:
            cur.execute("SELECT u.name, p.title, r.score FROM recommendations r JOIN users u ON u.id=r.user_id "
                        "JOIN postings p ON p.id=r.posting_id WHERE p.source='sample' ORDER BY u.id, r.score DESC")
            for r in cur.fetchall():
                print(f"[seed] {r['name']}  {float(r['score']):.2f}  {r['title'][:40]}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
