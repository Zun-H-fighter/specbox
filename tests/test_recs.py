import json
import uuid
from datetime import date, timedelta

import pytest

from app.recs import build_cards, dday, reason_chips

TODAY = date(2026, 12, 20)


def test_dday():
    assert dday(TODAY, TODAY) == ("D-day", "soon")
    assert dday(TODAY + timedelta(days=3), TODAY) == ("D-3", "soon")
    assert dday(TODAY + timedelta(days=4), TODAY) == ("D-4", "normal")
    assert dday(TODAY - timedelta(days=1), TODAY) == ("마감", "none")
    assert dday(None, TODAY) == ("마감일 미정", "none")


def test_reason_chips_근거객체():
    chips = reason_chips(json.dumps({"keywords": ["Python"], "ncs": ["R600020"], "regions": ["R3012"],
                                     "edu_ok": True, "penalized": False}))
    assert [c["kind"] for c in chips] == ["keyword", "reason", "reason", "reason"]
    assert chips[1]["text"] == "희망 직무 · 정보통신" and chips[2]["text"] == "지역 · 대전"


def test_reason_chips_감점_예전형식_빈값():
    assert reason_chips({"penalized": True})[0]["kind"] == "warn"
    assert reason_chips(["AWS"]) == [{"text": "AWS", "kind": "keyword"}]
    assert reason_chips(None) == []


def test_build_cards_점수_퍼센트():
    row = {"deadline": TODAY + timedelta(days=2), "score": "0.8500", "matched_keywords": "{}"}
    c = build_cards([row], TODAY)[0]
    assert c["score_pct"] == 85 and c["dday"] == "D-2" and c["dday_level"] == "soon"


# ---- 실제 DB: 정보통신 공고가 시설미화원 공고보다 위
@pytest.fixture
def db_user(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    from app.db import get_conn
    try:
        conn = get_conn()
    except Exception as e:                                   # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO users (email, name, desired_fields, skills) VALUES (%s,'추천테스트',%s,%s)",
                    [f"rec{uuid.uuid4().hex[:8]}@test.local",
                     json.dumps({"ncs": ["R600020"], "regions": ["R3012"], "edu": "R7050"}),
                     json.dumps(["ADsP", "Python"])])
        uid = cur.lastrowid
    conn.commit()
    created = []
    yield conn, uid, created
    with conn.cursor() as cur:
        cur.execute("DELETE FROM recommendations WHERE user_id=%s", [uid])
        cur.execute("DELETE FROM users WHERE id=%s", [uid])
        for pid in created:
            cur.execute("DELETE FROM recommendations WHERE posting_id=%s", [pid])
            cur.execute("DELETE FROM postings WHERE id=%s", [pid])
    conn.commit()
    conn.close()


def test_홈_정보통신_공고가_시설미화원보다_위(db_user):
    from fastapi.testclient import TestClient
    from app.main import app
    from scripts.seed import sample_postings
    from worker.jobs import ingest, recommend
    conn, uid, created = db_user
    today = date.today()
    ai, fac = sample_postings(today)
    with conn.cursor() as cur:
        for row, tag in ((ai, "정보통신공고"), (fac, "시설미화원공고")):
            row = {**row, "source_id": 900000000 + uuid.uuid4().int % 99999999, "title": f"[테스트] {tag}"}
            ingest.upsert_detail(cur, row)
            cur.execute("SELECT id FROM postings WHERE source='sample' AND source_id=%s", [row["source_id"]])
            created.append(cur.fetchone()["id"])
    conn.commit()
    recommend.handle({"user_ids": [uid]}, conn)

    client = TestClient(app, base_url="http://localhost:8000", follow_redirects=False)
    assert client.get("/").status_code == 303                 # 쿠키 없음 → /users
    client.cookies.set("specbox_user", str(uid))
    r = client.get("/")
    assert r.status_code == 200
    assert r.text.index("[테스트] 정보통신공고") < r.text.index("[테스트] 시설미화원공고")
    assert "제목에 희망 분야 단서 없음" in r.text and "ADsP" in r.text
    client.close()
