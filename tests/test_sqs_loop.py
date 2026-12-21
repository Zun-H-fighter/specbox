"""SQS 폴링 루프 — 가짜 SQS 클라이언트로 성공 삭제 / 실패 보존·가시성 단축 / DB 없이 검증."""
import json

import pytest

from worker import sqs_loop


class FakeConn:
    def close(self):
        pass


class FakeSqs:
    def __init__(self, messages):
        self.messages, self.deleted, self.visibility = messages, [], []

    def receive_message(self, **kw):
        assert kw["AttributeNames"] == ["ApproximateReceiveCount"] and kw["WaitTimeSeconds"] >= 1
        return {"Messages": self.messages}

    def delete_message(self, **kw):
        self.deleted.append(kw["ReceiptHandle"])

    def change_message_visibility(self, **kw):
        self.visibility.append((kw["ReceiptHandle"], kw["VisibilityTimeout"]))


def msg(job_type, handle, receives="1", payload=None):
    body = json.dumps({"job_type": job_type, "payload": payload or {}, "requested_at": "2026-12-20T00:00:00Z", "attempt": 1})
    return {"Body": body, "ReceiptHandle": handle, "Attributes": {"ApproximateReceiveCount": receives}}


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(sqs_loop, "dispatch", lambda m, conn: seen.append(m["job_type"]))
    return seen


def test_성공한_메시지만_삭제(calls, capsys):
    sqs = FakeSqs([msg("recommend_batch", "h1")])
    assert sqs_loop.poll_once(sqs, "q", wait_seconds=1, conn_factory=FakeConn) == 1
    assert sqs.deleted == ["h1"] and calls == ["recommend_batch"] and sqs.visibility == []
    assert "job_type=recommend_batch ok receives=1" in capsys.readouterr().out


def test_실패하면_삭제하지_않고_10초_뒤_재시도로_줄인다(monkeypatch, capsys):
    def boom(m, conn):
        raise RuntimeError("fail_test: 의도된 실패")
    monkeypatch.setattr(sqs_loop, "dispatch", boom)
    sqs = FakeSqs([msg("fail_test", "h2", receives="2")])
    assert sqs_loop.poll_once(sqs, "q", wait_seconds=1, conn_factory=FakeConn) == 0
    assert sqs.deleted == [] and sqs.visibility == [("h2", 10)]
    out = capsys.readouterr().out
    assert "job_type=fail_test FAIL receives=2" in out and "RuntimeError" in out


def test_깨진_메시지도_삭제하지_않는다(calls):
    sqs = FakeSqs([{"Body": "not json", "ReceiptHandle": "h3", "Attributes": {}}])
    assert sqs_loop.poll_once(sqs, "q", wait_seconds=1, conn_factory=FakeConn) == 0
    assert sqs.deleted == [] and sqs.visibility == [("h3", 10)] and calls == []   # DLQ까지 가서 사람이 본다


def test_실패한_메시지가_있어도_다음_메시지는_처리(monkeypatch):
    seen = []
    def sometimes(m, conn):
        if m["job_type"] == "fail_test":
            raise RuntimeError("x")
        seen.append(m["job_type"])
    monkeypatch.setattr(sqs_loop, "dispatch", sometimes)
    sqs = FakeSqs([msg("fail_test", "a"), msg("recommend_batch", "b")])
    assert sqs_loop.poll_once(sqs, "q", wait_seconds=1, conn_factory=FakeConn) == 1
    assert sqs.deleted == ["b"] and seen == ["recommend_batch"]


def test_로그에_payload는_찍지_않는다(calls, capsys):
    sqs = FakeSqs([msg("recommend_batch", "h", payload={"secret": "TOPSECRET"})])
    sqs_loop.poll_once(sqs, "q", wait_seconds=1, conn_factory=FakeConn)
    assert "TOPSECRET" not in capsys.readouterr().out
