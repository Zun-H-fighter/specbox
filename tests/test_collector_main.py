import json

import pytest

from collector import fetch
from common.jobs_queue import local_queue_path
from common.postings_store import get_json, put_json


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_MODE", "local")
    monkeypatch.setenv("QUEUE_MODE", "local")
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    calls = {"detail": []}
    items = [{"recrutPblntSn": 1}, {"recrutPblntSn": 2}, {"recrutPblntSn": 3}]
    monkeypatch.setattr(fetch, "fetch_list_all", lambda: (items, 1))
    monkeypatch.setattr(fetch, "fetch_detail", lambda sn: calls["detail"].append(sn) or {"recrutPblntSn": sn})
    return calls


def _jobs():
    return [json.loads(l) for l in local_queue_path().read_text(encoding="utf-8").splitlines()]


def test_첫수집은_전부_상세호출(env, capsys):
    fetch.main()
    assert env["detail"] == [1, 2, 3]
    out = capsys.readouterr().out
    assert "list_calls=1 detail_calls=3 new=3" in out
    job = _jobs()[0]
    assert job["job_type"] == "ingest_postings" and len(job["payload"]["detail_keys"]) == 3


def test_known_sn이_있으면_새것만_상세호출(env, capsys):
    put_json(fetch.KNOWN_SN_KEY, [1, 2])
    fetch.main()
    assert env["detail"] == [3]
    assert "detail_calls=1 new=1" in capsys.readouterr().out


def test_모두_known이면_상세호출_0(env, capsys):
    put_json(fetch.KNOWN_SN_KEY, [1, 2, 3])
    fetch.main()
    assert env["detail"] == []
    assert "detail_calls=0 new=0" in capsys.readouterr().out
    assert _jobs()[0]["payload"]["detail_keys"] == []


def test_상세_실패하면_메시지_안보냄(env, monkeypatch):
    def boom(sn):
        raise RuntimeError("API error")
    monkeypatch.setattr(fetch, "fetch_detail", boom)
    with pytest.raises(RuntimeError):
        fetch.main()
    assert not local_queue_path().exists()


def test_get_json_없는키는_default(env):
    assert get_json("state/none.json", default=[]) == []
