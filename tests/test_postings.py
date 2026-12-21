import json
import uuid
from datetime import date, timedelta

import pytest

from app.postings import file_groups, names, safe_http_url, view
from app.codes import REGIONS


def test_safe_http_url():
    assert safe_http_url("https://a.example/x") == "https://a.example/x"
    for bad in ("javascript:alert(1)", "ftp://a", "", None, "https://u:p@a.example", "//a.example"):
        assert safe_http_url(bad) == ""


def test_file_groups_공고문이_앞_위험링크_제외():
    files = [{"name": "지원서", "type": "B", "url": "https://x/b"},
             {"name": "공고문", "type": "A", "url": "https://x/a"},
             {"name": "악성", "type": "A", "url": "javascript:alert(1)"},
             {"name": "기타", "type": None, "url": "https://x/z"}]
    g = file_groups(json.dumps(files))
    assert [x["type"] for x in g] == ["A", "B", "Z"]
    assert [f["name"] for f in g[0]["files"]] == ["공고문"]
    assert file_groups("[]") == [] and file_groups(None) == []


def test_names_코드를_이름으로():
    assert names("R3012, R3024,R9999", REGIONS) == ["대전", "전북", "R9999"]
    assert names(None, REGIONS) == []


def test_view_json_해석():
    v = view({"keywords": '["Python"]', "required_docs": None, "files": "[]", "source_url": "https://a.example",
              "ncs_codes": "R600020", "region_codes": None, "edu_codes": "R7010"})
    assert v["keywords"] == ["Python"] and v["required_docs"] == [] and v["ncs_list"] == ["정보통신"]
    assert v["source_link"] == "https://a.example" and v["edu_list"] == ["학력무관"]


@pytest.fixture
def db_post(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    from app.db import get_conn
    try:
        conn = get_conn()
    except Exception as e:                                   # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    from scripts.seed import sample_postings
    from worker.jobs import ingest
    row = {**sample_postings(date.today())[1], "source_id": 900000000 + uuid.uuid4().int % 99999999}  # 시설미화원(첨부 있음)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO users (email, name, desired_fields, skills) VALUES (%s,'상세테스트','{}','[]')",
                    [f"po{uuid.uuid4().hex[:8]}@test.local"])
        uid = cur.lastrowid
        ingest.upsert_detail(cur, row)
        cur.execute("SELECT id FROM postings WHERE source='sample' AND source_id=%s", [row["source_id"]])
        pid = cur.fetchone()["id"]
    conn.commit()
    yield conn, uid, pid
    with conn.cursor() as cur:
        cur.execute("DELETE FROM notifications WHERE user_id=%s", [uid])        # 지원 등록이 만든 행부터
        cur.execute("DELETE c FROM checklist_items c JOIN applications a ON a.id=c.application_id WHERE a.user_id=%s", [uid])
        cur.execute("DELETE FROM applications WHERE user_id=%s", [uid])
        cur.execute("DELETE FROM users WHERE id=%s", [uid])
        cur.execute("DELETE FROM postings WHERE id=%s", [pid])
    conn.commit()
    conn.close()


def test_상세_화면_필수요소(db_post):
    from fastapi.testclient import TestClient
    from app.main import app
    conn, uid, pid = db_post
    client = TestClient(app, base_url="http://localhost:8000", follow_redirects=False)
    assert client.get(f"/postings/{pid}").status_code == 303          # 쿠키 없음
    client.cookies.set("specbox_user", str(uid))
    r = client.get(f"/postings/{pid}")
    assert r.status_code == 200
    t = r.text
    assert "원문 공고로 이동" in t and "https://www.comwel.or.kr/recruit/hp/main.do" in t     # source_url
    assert "공고문 받기" in t and "opendata.alio.go.kr/recruit/downloadAtchFile" in t          # files type A
    assert "출처: 공공데이터포털 재정경제부_공공기관 채용정보 조회서비스" in t
    assert "지원 건으로 등록" in t and "<details" in t and "에너지관리기사" in t
    assert client.get("/postings/99999999").status_code == 404
    # 지원 등록 후에는 체크리스트 보기로 바뀐다
    assert client.post(f"/role-b/postings/{pid}/apply").status_code == 303
    t2 = client.get(f"/postings/{pid}").text
    assert "지원 건으로 등록" not in t2 and "제출서류 체크리스트 보기" in t2
    client.close()
