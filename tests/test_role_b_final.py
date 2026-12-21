"""B 회귀 검증. A의 실제 데이터를 쓰지 않는다."""
from datetime import date, datetime, timezone
from unittest.mock import patch
import io
import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from app.checklist import judge_item, build_user_item, normalize_user_rule
from app.main import app
from app.role_b_db import transaction
from scripts.role_b_scheduler import tick


@pytest.mark.parametrize("rule", [{"name":"정보처리기사 자격증 사본"}, {"any_of_names":["정보처리기사"]}])
def test_full_certificate_name(rule):
    item = {"doc_type":"certificate", "rule":rule}
    docs = [{"id":1, "doc_type":"certificate", "title":"기사"}]
    assert judge_item(item,docs,date.today()) == ("missing",None)
    docs.append({"id":2, "doc_type":"certificate", "title":"정보처리기사 (시연)"})
    assert judge_item(item,docs,date.today()) == ("ready",2)


def test_scheduler_kst():
    with patch("scripts.role_b_scheduler.job_mode",return_value="sqs"), patch("scripts.role_b_scheduler.enqueue") as publish:
        assert tick(datetime(2026,12,19,23,59,tzinfo=timezone.utc),None) is None
        now = datetime(2026,12,20,0,0,tzinfo=timezone.utc)
        day = tick(now,None)
        assert day == date(2026,12,20)
        assert tick(now,day) == day
        publish.assert_called_once_with("send_notifications",{})
        with pytest.raises(RuntimeError):
            publish.side_effect=RuntimeError("queue unavailable")
            tick(now,None)
    with patch("scripts.role_b_scheduler.job_mode",return_value="local"), patch("scripts.role_b_scheduler.send_due") as send:
        tick(now,None)
        send.assert_called_once_with()


def test_sensitive_text():
    fake = "000000-0000000"
    with pytest.raises(ValueError):
        build_user_item("other",fake)
    with pytest.raises(ValueError):
        normalize_user_rule("certificate",{"name":fake})
    from app.role_b import current_user
    app.dependency_overrides[current_user]=lambda: 42
    try:
        with TestClient(app) as client:
            assert client.post("/vault", data={"doc_type":"resume","title":fake}).status_code == 400
    finally:
        app.dependency_overrides.pop(current_user,None)


@pytest.mark.skipif(os.getenv("B_TEST_MYSQL")!="1",reason="로컬 MySQL 선택 테스트")
def test_real_vault_worker_pdf(tmp_path,monkeypatch):
    from pypdf import PdfWriter
    from worker.main import run_local_once
    for key,value in {"STORAGE_ROOT":str(tmp_path),"STORAGE_MODE":"local","QUEUE_MODE":"local"}.items():
        monkeypatch.setenv(key,value)
    with transaction() as cur:
        cur.execute("INSERT INTO users(email,name) VALUES (%s,'시연')",(uuid.uuid4().hex+"@example.invalid",))
        uid=cur.lastrowid
    try:
        writer=PdfWriter()
        writer.add_blank_page(width=100,height=100)
        stream=io.BytesIO()
        writer.write(stream)
        data=stream.getvalue()
        with TestClient(app) as client:
            client.cookies.set("specbox_user",str(uid))
            assert "정확한 자격증 이름" in client.get("/vault?new=1").text
            response=client.post("/vault",data={"doc_type":"certificate","title":"정보처리기사"},
                                 files={"file":("demo.pdf",data,"application/pdf")})
            assert response.status_code==200
            assert run_local_once()==1
            with transaction() as cur:
                cur.execute("SELECT id,s3_key,processing_metadata FROM documents WHERE user_id=%s",(uid,))
                row=cur.fetchone()
            meta=json.loads(row["processing_metadata"])
            assert (meta["size_bytes"],meta["pdf_pages"],meta["extension"])==(len(data),1,".pdf")
            assert "PDF 1페이지" in client.get("/vault").text
            path=tmp_path/"originals"/row["s3_key"]
            assert path.read_bytes()==data
            url=f"/vault/{row['id']}"
            assert client.post(url+"/edit",data={"doc_type":"certificate","title":"수정한 정보처리기사"}).status_code==200
            assert client.post(url+"/delete").status_code==200
            assert not path.exists()
            assert run_local_once()==1
    finally:
        with transaction() as cur:
            cur.execute("DELETE FROM documents WHERE user_id=%s",(uid,))
            cur.execute("DELETE FROM users WHERE id=%s",(uid,))
