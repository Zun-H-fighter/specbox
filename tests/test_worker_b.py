"""Worker가 B 작업(알림 발송·서류 처리)과 실패 시연 작업을 처리하는지 — 로컬 큐 → worker.main."""
import json
import uuid
from datetime import timedelta

import pytest

from app.role_b_config import today_kst
from common.jobs_queue import local_queue_path, send_job


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))            # 큐 파일 격리
    monkeypatch.setenv("QUEUE_MODE", "local")
    monkeypatch.setenv("NOTIFY_MODE", "console")
    from app.role_b_db import transaction
    try:
        with transaction() as cur:
            cur.execute("SELECT 1")
    except Exception as e:                                       # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    ids = {}
    with transaction() as cur:
        cur.execute("INSERT INTO users (email, name, desired_fields, skills) VALUES (%s,'알림테스트','{}','[]')",
                    [f"nt{uuid.uuid4().hex[:8]}@test.local"])
        ids["uid"] = cur.lastrowid
        cur.execute("""INSERT INTO postings (source, source_id, org_name, title, deadline, required_docs, raw_json)
                       VALUES ('sample', %s, '알림기관', '알림 테스트 공고', %s, '[]', '{}')""",
                    [900000000 + uuid.uuid4().int % 99999999, today_kst() + timedelta(days=10)])
        ids["pid"] = cur.lastrowid
        cur.execute("INSERT INTO applications (user_id, posting_id) VALUES (%s,%s)", [ids["uid"], ids["pid"]])
        ids["aid"] = cur.lastrowid
        # 오늘 보낼 알림 1건(미발송)
        cur.execute("""INSERT INTO notifications (user_id, application_id, kind, send_on, dedup_key)
                       VALUES (%s,%s,'deadline_d3',%s,%s)""",
                    [ids["uid"], ids["aid"], today_kst(), f"{ids['aid']}:deadline_d3:{today_kst().isoformat()}"])
        ids["nid"] = cur.lastrowid
    yield ids
    with transaction() as cur:
        cur.execute("DELETE FROM notifications WHERE user_id=%s", [ids["uid"]])
        cur.execute("DELETE FROM applications WHERE id=%s", [ids["aid"]])
        cur.execute("DELETE FROM users WHERE id=%s", [ids["uid"]])
        cur.execute("DELETE FROM postings WHERE id=%s", [ids["pid"]])


def _sent_at(nid):
    from app.role_b_db import transaction
    with transaction() as cur:
        cur.execute("SELECT sent_at FROM notifications WHERE id=%s", [nid])
        return cur.fetchone()["sent_at"]


def test_send_notifications_작업이_콘솔로_메일본문을_출력하고_sent_at을_채운다(db, capsys):
    from worker.main import run_local_once
    send_job("send_notifications", {"force": True, "application_id": db["aid"]})
    assert run_local_once() == 1
    out = capsys.readouterr().out
    assert "[메일 시뮬레이션]" in out and "알림테스트 님" in out and "공고 마감 3일 전" in out
    assert f"/applications/{db['aid']}" in out and "제출서류는 공고문을 기준으로 확인하세요" in out
    assert "@test.local" not in out                              # 받는 사람 이메일은 출력하지 않는다
    assert _sent_at(db["nid"]) is not None


def test_같은_발송을_두번_해도_메일은_한번(db, capsys):
    from worker.main import run_local_once
    send_job("send_notifications", {"force": True, "application_id": db["aid"]})
    send_job("send_notifications", {"force": True, "application_id": db["aid"]})
    run_local_once()
    assert capsys.readouterr().out.count("[메일 시뮬레이션]") == 1   # 이미 sent_at이 있어 중복 발송 없음


def test_process_document_작업이_연결됨(db):
    from worker.main import run_local_once
    from app.role_b_db import transaction
    with transaction() as cur:                                   # 링크만 있는 포트폴리오: 원본 파일 없이 처리 가능
        cur.execute("INSERT INTO documents (user_id, doc_type, title, link_url) VALUES (%s,'portfolio','포폴','https://example.invalid/p')",
                    [db["uid"]])
        did = cur.lastrowid
    try:
        send_job("process_document", {"user_id": db["uid"], "document_id": did})
        assert run_local_once() == 1
    finally:
        with transaction() as cur:
            cur.execute("DELETE FROM documents WHERE id=%s", [did])


def test_fail_test는_실패하고_메시지는_큐에_남는다(db):
    from worker.main import run_local_once
    send_job("fail_test", {})
    with pytest.raises(RuntimeError, match="fail_test"):
        run_local_once()
    left = [json.loads(l) for l in local_queue_path().read_text(encoding="utf-8").splitlines()]
    assert [m["job_type"] for m in left] == ["fail_test"]        # 삼키지 않는다 → 재시도·DLQ 대상


def test_알_수_없는_작업은_거부(db):
    from worker.main import run_local_once
    send_job("nope", {})
    with pytest.raises(ValueError, match="알 수 없는 job_type"):
        run_local_once()


def test_다른_지원건_알림은_건드리지_않는다(db):
    """application_id로 제한하면 오늘 보낼 다른 사람 알림(데모 데이터 등)은 발송 처리되지 않는다."""
    from app.role_b_db import transaction
    from worker.main import run_local_once
    with transaction() as cur:
        cur.execute("INSERT INTO users (email, name, desired_fields, skills) VALUES (%s,'타인','{}','[]')",
                    [f"ot{uuid.uuid4().hex[:8]}@test.local"])
        other = cur.lastrowid
        cur.execute("INSERT INTO applications (user_id, posting_id) VALUES (%s,%s)", [other, db["pid"]])
        other_app = cur.lastrowid
        cur.execute("""INSERT INTO notifications (user_id, application_id, kind, send_on, dedup_key)
                       VALUES (%s,%s,'deadline_d1',%s,%s)""",
                    [other, other_app, today_kst(), f"{other_app}:deadline_d1:{today_kst().isoformat()}"])
        other_nid = cur.lastrowid
    try:
        send_job("send_notifications", {"force": True, "application_id": db["aid"]})
        run_local_once()
        assert _sent_at(db["nid"]) is not None and _sent_at(other_nid) is None
    finally:
        with transaction() as cur:
            cur.execute("DELETE FROM notifications WHERE user_id=%s", [other])
            cur.execute("DELETE FROM applications WHERE id=%s", [other_app])
            cur.execute("DELETE FROM users WHERE id=%s", [other])
