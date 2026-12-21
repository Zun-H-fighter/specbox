"""NOTIFY_MODE=sns 발송 형식 — 가짜 boto3 클라이언트로 검증(AWS 호출 없음)."""
import sys
import types

import pytest

from worker import notify

ROW = {"kind": "deadline_d3", "company": "한국수자원공사", "title": "[샘플] AI 인턴", "deadline": "2026-12-29",
       "application_id": 7, "dedup_key": "7:deadline_d3:2026-12-26", "recipient_name": "김정보"}


@pytest.fixture
def fake_sns(monkeypatch):
    calls = []

    class Client:
        def publish(self, **kw):
            calls.append(kw)

    fake = types.SimpleNamespace(client=lambda name, region_name=None: Client())
    monkeypatch.setitem(sys.modules, "boto3", fake)
    monkeypatch.setenv("NOTIFY_MODE", "sns")
    monkeypatch.setenv("B_SNS_TOPIC_ARN", "arn:aws:sns:us-east-1:000000000000:specbox-alerts")
    monkeypatch.setenv("B_ALLOW_DEMO_SNS", "1")
    monkeypatch.setenv("APP_BASE_URL", "http://alb.example")
    return calls


def test_sns_본문에_공고_마감_링크_안내가_있고_제목은_ASCII(fake_sns):
    notify.send_message(ROW)
    (c,) = fake_sns
    assert c["Subject"] == "SpecBox reminder" and c["Subject"].isascii()
    m = c["Message"]
    assert "한국수자원공사" in m and "마감 2026-12-29" in m and "http://alb.example/applications/7" in m
    assert "제출서류는 공고문을 기준으로 확인하세요" in m and "김정보 님" in m
    assert "@" not in m                                     # 이메일 주소는 본문에 넣지 않는다


def test_sns는_데모_허용_플래그가_없으면_거부(fake_sns, monkeypatch):
    monkeypatch.delenv("B_ALLOW_DEMO_SNS")
    with pytest.raises(RuntimeError, match="B_ALLOW_DEMO_SNS"):
        notify.send_message(ROW)
    assert fake_sns == []


def test_토픽이_없으면_거부(fake_sns, monkeypatch):
    monkeypatch.delenv("B_SNS_TOPIC_ARN")
    monkeypatch.delenv("SNS_TOPIC_ARN", raising=False)
    with pytest.raises(RuntimeError, match="SNS_TOPIC_ARN"):
        notify.send_message(ROW)
