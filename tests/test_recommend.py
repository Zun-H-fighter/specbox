import json
import uuid
from pathlib import Path

import pytest

from collector.parse import extract_keywords, to_posting
from worker.jobs import recommend
from worker.jobs.recommend import score_posting

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
USER = {"desired_fields": {"ncs": ["R600020"], "regions": ["R3012"], "edu": "R7050"},
        "skills": ["정보처리기사", "Python", "AWS"]}
IT = {"title": "[대전] 클라우드 서버 개발 신입 채용", "ncs_codes": "R600020", "ncs_names": "정보통신",
      "region_codes": "R3012", "edu_codes": "R7010,R7050", "keywords": ["Python", "AWS", "클라우드", "정보통신"]}


def _facility():
    item = json.loads((SAMPLES / "alio_detail.json").read_text(encoding="utf-8"))["result"]
    p = to_posting(item)
    p["keywords"] = extract_keywords(p)
    return p


def test_it공고_만점_근거():
    score, why = score_posting(USER, IT)
    assert score == 1.0
    assert why["keywords"] == ["Python", "AWS"] and why["ncs"] == ["R600020"] and why["edu_ok"]
    assert not why["penalized"]


def test_시설미화원_공고는_정보통신_공고보다_아래():
    fac = _facility()
    assert "R600020" in fac["ncs_codes"]                   # NCS만 보면 정보통신으로 잡히는 오탐
    s_fac, why = score_posting(USER, fac)
    s_it, _ = score_posting(USER, IT)
    assert why["penalized"] and s_fac < s_it
    assert s_fac < 0.5 <= s_it


def test_희망분야_단서_없으면_감점_있으면_감점없음():
    _, why = score_posting(USER, {**IT, "title": "직원 채용", "keywords": ["정보통신"]})
    assert why["penalized"]
    _, why = score_posting(USER, {**IT, "title": "정보시스템 운영", "keywords": []})
    assert not why["penalized"]


def test_기관명_개발원은_단서가_아님():
    _, why = score_posting(USER, {**IT, "title": "우체국금융개발원 2027년 1차 공개채용 공고", "keywords": ["정보통신"]})
    assert why["penalized"]
    _, why = score_posting(USER, {**IT, "title": "백엔드 개발자 채용", "keywords": []})
    assert not why["penalized"]


def test_영문_단서는_단어경계():
    # 'it'이 'monitoring'에 걸리면 안 된다
    _, why = score_posting({"desired_fields": {"ncs": ["R600020"]}, "skills": []},
                           {"title": "monitoring staff", "ncs_codes": "R600020", "keywords": []})
    assert why["penalized"]


def test_힌트_없는_분야는_감점_안함_점수_범위():
    s, why = score_posting({"desired_fields": {"ncs": ["R600099"]}, "skills": []}, {"title": "x", "ncs_codes": "R600099"})
    assert not why["penalized"] and s == 0.4
    s, _ = score_posting({}, {})
    assert s == 0.0


def test_학력무관과_본인학력():
    u = {"desired_fields": {"edu": "R7050"}}
    assert score_posting(u, {"edu_codes": "R7010"})[1]["edu_ok"]
    assert score_posting(u, {"edu_codes": "R7050,R7060"})[1]["edu_ok"]
    assert not score_posting(u, {"edu_codes": "R7060"})[1]["edu_ok"]
    assert not score_posting(u, {"edu_codes": None})[1]["edu_ok"]


# ---- DB 필요 (docker compose up -d db)
@pytest.fixture
def conn():
    from app.db import get_conn
    try:
        c = get_conn()
    except Exception as e:                                   # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    yield c
    c.close()


def test_handle_upsert_멱등(conn):
    from datetime import date
    tag = uuid.uuid4().hex[:8]
    sn = 900000000 + int(tag, 16) % 99999999
    with conn.cursor() as cur:
        cur.execute("INSERT INTO users (email, name, desired_fields, skills) VALUES (%s,%s,%s,%s)",
                    [f"t{tag}@test.local", "t", json.dumps(USER["desired_fields"]), json.dumps(USER["skills"])])
        uid = cur.lastrowid
        cur.execute("INSERT INTO postings (source, source_id, org_name, title, deadline, ncs_codes, ncs_names, "
                    "region_codes, edu_codes, keywords, raw_json) VALUES ('alio',%s,'테스트기관',%s,%s,%s,%s,%s,%s,%s,'{}')",
                    [sn, IT["title"], date(2099, 1, 1), IT["ncs_codes"], IT["ncs_names"], IT["region_codes"],
                     IT["edu_codes"], json.dumps(IT["keywords"], ensure_ascii=False)])
        pid = cur.lastrowid
    conn.commit()
    try:
        for _ in range(2):
            recommend.handle({"user_ids": [uid]}, conn)
        with conn.cursor() as cur:
            cur.execute("SELECT score, matched_keywords FROM recommendations WHERE user_id=%s AND posting_id=%s", [uid, pid])
            r = cur.fetchall()
        assert len(r) == 1 and float(r[0]["score"]) == 1.0
        assert json.loads(r[0]["matched_keywords"])["keywords"] == ["Python", "AWS"]
    finally:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM recommendations WHERE user_id=%s", [uid])
            cur.execute("DELETE FROM postings WHERE id=%s", [pid])
            cur.execute("DELETE FROM users WHERE id=%s", [uid])
        conn.commit()


def test_seed_샘플공고_구성():
    from datetime import date
    from scripts.seed import sample_postings
    today = date(2026, 12, 20)
    rows = sample_postings(today)
    assert len(rows) == 2 and all(r["source"] == "sample" for r in rows)
    assert all(r["title"].startswith("[샘플]") and r["deadline"] > today for r in rows)
    assert {r["source_id"] for r in rows} == {307285, 307319}
    types = [d["doc_type"] for d in json.loads(rows[0]["required_docs"])]
    assert "graduation_expected" in types and "english_speaking" in types
