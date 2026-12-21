import json
import uuid

import pytest

from app.profile import parse_profile, parse_skills


def test_skills_파싱_중복_공백():
    assert parse_skills("정보처리기사, Python ,python\nAWS,, ") == ["정보처리기사", "Python", "AWS"]
    assert parse_skills("") == []


def test_skills_한도():
    with pytest.raises(ValueError):
        parse_skills(",".join(f"s{i}" for i in range(31)))
    with pytest.raises(ValueError):
        parse_skills("x" * 51)


def test_parse_profile_정상():
    p = parse_profile(" 김정보 ", "", ["R600020", "R600020"], ["R3012"], "R7050", "Python")
    assert p == {"name": "김정보", "major": None,
                 "desired_fields": {"ncs": ["R600020"], "regions": ["R3012"], "edu": "R7050"}, "skills": ["Python"]}


@pytest.mark.parametrize("args", [
    ("", "", ["R600020"], [], "R7050", ""),                 # 이름 없음
    ("a", "", [], [], "R7050", ""),                         # 직무 없음
    ("a", "", ["R999999"], [], "R7050", ""),                # 없는 NCS 코드
    ("a", "", ["R600020"], ["R0000"], "R7050", ""),         # 없는 지역 코드
    ("a", "", ["R600020"], [], "R7010", ""),                # 학력무관은 사용자 학력이 아님
])
def test_parse_profile_거부(args):
    with pytest.raises(ValueError):
        parse_profile(*args)


# ---- 웹 흐름 (DB 필요: docker compose up -d db)
@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("QUEUE_MODE", "local")
    monkeypatch.setattr("app.settings.QUEUE_MODE", "local")
    from fastapi.testclient import TestClient
    from app.db import get_conn
    try:
        conn = get_conn()
    except Exception as e:                                   # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    from app.main import app
    uid = None
    with conn.cursor() as cur:
        cur.execute("INSERT INTO users (email, name, desired_fields, skills) VALUES (%s,'웹테스트','{}','[]')",
                    [f"web{uuid.uuid4().hex[:8]}@test.local"])
        uid = cur.lastrowid
    conn.commit()
    client = TestClient(app, base_url="http://localhost:8000", follow_redirects=False)
    yield client, uid, conn
    with conn.cursor() as cur:
        cur.execute("DELETE FROM recommendations WHERE user_id=%s", [uid])
        cur.execute("DELETE FROM users WHERE id=%s", [uid])
    conn.commit()
    conn.close()
    client.close()


def test_쿠키_없으면_users로(web):
    client, _, _ = web
    r = client.get("/profile")
    assert r.status_code == 303 and r.headers["location"] == "/users"
    assert client.get("/users").status_code == 200


def test_사용자_선택_프로필_저장_추천_재계산(web):
    client, uid, conn = web
    r = client.post("/users/select", data={"user_id": uid})
    assert r.status_code == 303 and "specbox_user" in r.headers["set-cookie"]
    assert "HttpOnly" in r.headers["set-cookie"]
    client.cookies.set("specbox_user", str(uid))
    assert "웹테스트" in client.get("/profile").text

    r = client.post("/profile", data={"name": "웹테스트2", "major": "컴공", "ncs": ["R600020"],
                                      "regions": ["R3012"], "edu": "R7050", "skills": "Python, AWS"})
    assert r.status_code == 303 and r.headers["location"] == "/profile?saved=1"
    with conn.cursor() as cur:
        cur.execute("SELECT name, desired_fields, skills FROM users WHERE id=%s", [uid])
        u = cur.fetchone()
        cur.execute("SELECT COUNT(*) AS n FROM recommendations WHERE user_id=%s", [uid])
        n = cur.fetchone()["n"]
        cur.execute("SELECT COUNT(*) AS n FROM postings WHERE deadline IS NULL OR deadline >= CURDATE()")
        open_postings = cur.fetchone()["n"]
    assert u["name"] == "웹테스트2" and json.loads(u["skills"]) == ["Python", "AWS"]
    assert json.loads(u["desired_fields"]) == {"ncs": ["R600020"], "regions": ["R3012"], "edu": "R7050"}
    assert n == open_postings > 0                       # 저장 즉시(로컬) 추천이 계산됐다


def test_잘못된_입력은_400이고_저장_안됨(web):
    client, uid, conn = web
    client.cookies.set("specbox_user", str(uid))
    r = client.post("/profile", data={"name": "x", "ncs": [], "edu": "R7050"})
    assert r.status_code == 400 and "희망 직무" in r.text
    with conn.cursor() as cur:
        cur.execute("SELECT name FROM users WHERE id=%s", [uid])
        assert cur.fetchone()["name"] == "웹테스트"


def test_다른_출처_POST는_403(web):
    client, uid, _ = web
    client.cookies.set("specbox_user", str(uid))
    r = client.post("/profile", data={"name": "x", "ncs": ["R600020"], "edu": "R7050"},
                    headers={"origin": "http://evil.example"})
    assert r.status_code == 403


def test_없는_사용자_쿠키는_거부(web):
    client, _, _ = web
    client.cookies.set("specbox_user", "99999999")
    assert client.get("/profile").status_code == 303
