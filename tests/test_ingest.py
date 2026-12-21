import json
import os
import uuid
from pathlib import Path

import pytest

from worker.jobs import ingest

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def _detail_item():
    return json.loads((SAMPLES / "alio_detail.json").read_text(encoding="utf-8"))["result"]


def test_build_row_컬럼과_json():
    row = ingest.build_row(_detail_item())
    for c in ingest._KEY_COLS + ingest._BASE_COLS + ingest._DETAIL_ONLY_COLS:
        assert c in row, c
    assert row["source"] == "alio" and row["source_id"] == 307319
    docs = json.loads(row["required_docs"])
    assert len(docs[0]["rule"]["any_of_names"]) == 13
    assert "정보통신" in json.loads(row["keywords"])


# ---- DB가 필요한 테스트: 접속 못 하면 건너뜀 (docker compose up -d db 후 실행)
@pytest.fixture
def conn():
    from app.db import get_conn
    try:
        c = get_conn()
    except Exception as e:                                   # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    yield c
    c.close()


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_MODE", "local")
    monkeypatch.setenv("QUEUE_MODE", "local")
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))


def _count(conn, sn):
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM postings WHERE source='alio' AND source_id=%s", [sn])
        return cur.fetchone()["n"]


def test_같은_메시지_두번_처리해도_행수_동일(conn, isolated):
    from common.postings_store import put_json
    sn = 900000000 + uuid.uuid4().int % 99999999            # 실제 공고와 겹치지 않는 번호
    item = {**_detail_item(), "recrutPblntSn": sn}
    put_json("raw/t/list.json", {"result": [{**item, "files": []}]})
    put_json(f"raw/t/{sn}.json", {"result": item})
    payload = {"s3_key": "raw/t/list.json", "detail_keys": [f"raw/t/{sn}.json"]}
    try:
        ingest.handle(payload, conn)
        n1 = _count(conn, sn)
        ingest.handle(payload, conn)
        assert n1 == _count(conn, sn) == 1
        # 목록 데이터만 있는 두 번째 수집이 files를 지우지 않는다
        put_json("raw/t2/list.json", {"result": [{**item, "files": [], "recrutPbancTtl": "제목 변경"}]})
        ingest.handle({"s3_key": "raw/t2/list.json", "detail_keys": []}, conn)
        with conn.cursor() as cur:
            cur.execute("SELECT title, files FROM postings WHERE source='alio' AND source_id=%s", [sn])
            r = cur.fetchone()
        assert r["title"] == "제목 변경" and len(json.loads(r["files"])) > 0
    finally:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM postings WHERE source='alio' AND source_id=%s", [sn])
        conn.commit()
