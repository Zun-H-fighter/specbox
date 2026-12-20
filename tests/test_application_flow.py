"""데모 시나리오 4~6단계를 실제 DB·HTTP로: 지원 등록 → 체크리스트 → 금고 업로드 재계산 → 항목 추가·제외 → 알림."""
import json
import re
import uuid
from datetime import timedelta

import pytest

from app.role_b_config import today_kst


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))        # 업로드 파일이 진짜 .storage에 안 남게
    monkeypatch.setenv("STORAGE_MODE", "local")
    monkeypatch.setenv("QUEUE_MODE", "local")
    from app.role_b_db import transaction
    try:
        with transaction() as cur:
            cur.execute("SELECT 1")
    except Exception as e:                                       # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    required = [
        {"doc_type": "transcript", "label": "성적증명서", "rule": {"issued_within_months": 3}, "optional": False, "evidence": "성적증명서 제출"},
        {"doc_type": "certificate", "label": "국가기술자격증 사본 (택1)", "rule": {"any_of_names": ["정보처리기사"]}, "optional": False, "evidence": "- 정보처리기사"},
        {"doc_type": "other", "label": "취업지원대상자 증명서 (해당자)", "rule": {"text": "취업지원대상자 증명서"}, "optional": True, "evidence": "해당자"},
    ]
    ids = {}
    with transaction() as cur:
        for k in ("a", "b"):
            cur.execute("INSERT INTO users (email, name, desired_fields, skills) VALUES (%s,%s,'{}','[]')",
                        [f"fl{k}{uuid.uuid4().hex[:8]}@test.local", f"흐름{k}"])
            ids[k] = cur.lastrowid
        cur.execute("""INSERT INTO postings (source, source_id, org_name, title, deadline, required_docs, raw_json)
                       VALUES ('sample', %s, '테스트기관', '흐름 테스트 공고', %s, %s, '{}')""",
                    [900000000 + uuid.uuid4().int % 99999999, today_kst() + timedelta(days=10),
                     json.dumps(required, ensure_ascii=False)])
        ids["pid"] = cur.lastrowid
    yield ids
    with transaction() as cur:
        for k in ("a", "b"):
            cur.execute("DELETE FROM notifications WHERE user_id=%s", [ids[k]])
            cur.execute("DELETE c FROM checklist_items c JOIN applications a ON a.id=c.application_id WHERE a.user_id=%s", [ids[k]])
            cur.execute("DELETE FROM applications WHERE user_id=%s", [ids[k]])
            cur.execute("DELETE FROM documents WHERE user_id=%s", [ids[k]])
            cur.execute("DELETE FROM users WHERE id=%s", [ids[k]])
        cur.execute("DELETE FROM postings WHERE id=%s", [ids["pid"]])


def _progress(html: str) -> str:
    return re.search(r"필수 \d+개 중 \d+개 준비됨", html).group(0)


def test_지원등록부터_알림까지(env):
    from fastapi.testclient import TestClient
    from app.main import app
    ids = env
    c = TestClient(app, base_url="http://localhost:8000")           # 리다이렉트를 따라간다
    c.cookies.set("specbox_user", str(ids["a"]))
    pid = ids["pid"]

    # 4) 지원 건 등록 → 체크리스트 화면(/applications/{id})으로 도착
    r = c.post(f"/role-b/postings/{pid}/apply")
    assert r.status_code == 200 and "/applications/" in str(r.url)
    aid = int(str(r.url).rsplit("/", 1)[1])
    assert _progress(r.text) == "필수 2개 중 0개 준비됨"
    assert "제출서류는 공고문을 기준으로 확인하세요" in r.text and "해당자만" in r.text

    # 5) 금고에 서류를 올리면 체크리스트가 자동 재계산된다
    up = c.post("/vault", data={"doc_type": "certificate", "title": "정보처리기사",
                               "issued_on": (today_kst() - timedelta(days=10)).isoformat()},
                files={"file": ("cert.pdf", b"%PDF-1.4 demo", "application/pdf")})
    assert up.status_code == 200
    r = c.get(f"/applications/{aid}")
    assert _progress(r.text) == "필수 2개 중 1개 준비됨" and "연결 서류 · 정보처리기사" in r.text

    # 항목 추가 → 직접 추가 배지, 분모 증가. 같은 항목을 또 추가하면 안내 문구
    r = c.post(f"/applications/{aid}/items", data={"doc_type": "english_speaking"})
    assert "직접 추가" in r.text and _progress(r.text) == "필수 3개 중 1개 준비됨"
    r = c.post(f"/applications/{aid}/items", data={"doc_type": "english_speaking"})
    assert "이미 같은 항목이 있습니다." in r.text and _progress(r.text) == "필수 3개 중 1개 준비됨"
    r = c.post(f"/applications/{aid}/items", data={"doc_type": "certificate", "label": ""})
    assert "자격증 이름 또는 서류 이름을 입력하세요." in r.text

    # 제외 → 분모 감소, 다시 포함 → 복원
    from app.role_b_db import transaction
    with transaction() as cur:
        cur.execute("SELECT id FROM checklist_items WHERE application_id=%s AND doc_type='transcript'", [aid])
        tid = cur.fetchone()["id"]
    r = c.post(f"/applications/{aid}/items/{tid}/exclude")
    assert _progress(r.text) == "필수 2개 중 1개 준비됨" and "제외됨" in r.text
    r = c.post(f"/applications/{aid}/items/{tid}/restore")
    assert _progress(r.text) == "필수 3개 중 1개 준비됨"

    # 6) 알림: 마감 D-3·D-1 예약, 성적증명서 없음은 알림 대상이 아니다
    r = c.get("/role-b/notifications")
    assert "공고 마감 3일 전" in r.text and "공고 마감 1일 전" in r.text

    # 다른 사용자는 남의 지원 건을 볼 수 없다
    c.cookies.set("specbox_user", str(ids["b"]))
    assert c.get(f"/applications/{aid}").status_code == 404
    assert c.post(f"/applications/{aid}/items/{tid}/exclude").status_code == 404
    c.close()
