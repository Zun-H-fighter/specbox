import json
from datetime import date
from pathlib import Path

import pytest

from collector.parse import clean_text, extract_required_docs, parse_ymd, to_posting

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


@pytest.fixture(scope="module")
def posting_307319() -> dict:
    item = json.loads((SAMPLES / "alio_detail.json").read_text(encoding="utf-8"))["result"]
    assert item["recrutPblntSn"] == 307319
    return to_posting(item)


@pytest.fixture(scope="module")
def docs_307319(posting_307319) -> list[dict]:
    return extract_required_docs(posting_307319)


def test_자격증_13개_택1(docs_307319):
    certs = [d for d in docs_307319 if d["doc_type"] == "certificate"]
    assert len(certs) == 1
    names = certs[0]["rule"]["any_of_names"]
    assert len(names) == 13
    assert "에너지관리기사" in names and "공조냉동기계기사" in names
    assert not certs[0]["optional"]


def test_소제목_분류라벨_자격증_안섞임(docs_307319):
    names = next(d for d in docs_307319 if d["doc_type"] == "certificate")["rule"]["any_of_names"]
    assert "통신기사" not in names      # [전기·기계·통신기사-기계분야] 소제목
    assert "산업기사" not in names      # (산업기사) 분류 라벨


def test_경력증명서(docs_307319):
    d = next(d for d in docs_307319 if d["label"] == "경력증명서")
    assert d["doc_type"] == "other" and not d["optional"]
    assert d["evidence"]


def test_취업지원대상자_optional(docs_307319):
    d = next(d for d in docs_307319 if d["label"].startswith("취업지원대상자"))
    assert d["optional"] is True


def test_졸업예정과_졸업_중복없음():
    posting = {"qualification_raw": "졸업(예정)증명서 제출", "preference_raw": None, "process_raw": None}
    types = [d["doc_type"] for d in extract_required_docs(posting)]
    assert types == ["graduation_expected"]


def test_졸업증명서만_있으면_graduation():
    posting = {"qualification_raw": "졸업증명서 제출", "preference_raw": None, "process_raw": None}
    assert [d["doc_type"] for d in extract_required_docs(posting)] == ["graduation"]


def test_parse_ymd():
    assert parse_ymd("20261201") == date(2026, 12, 1)
    assert parse_ymd("2026-12-01") is None   # 요청 형식은 응답 파서에서 거부
    assert parse_ymd("20261232") is None     # 없는 날짜
    assert parse_ymd(None) is None and parse_ymd("") is None


def test_clean_text():
    assert clean_text("a\r\n0 b\r\n\r\n\r\n\r\nc") == "a\n• b\n\nc"
    assert clean_text("  \n ") is None and clean_text(None) is None


def test_to_posting_기본필드(posting_307319):
    p = posting_307319
    assert p["source"] == "alio" and p["source_id"] == 307319
    assert p["org_name"] == "근로복지공단"
    assert p["deadline"] is None or isinstance(p["deadline"], date)
    assert isinstance(json.loads(p["files"]), list)


def test_serviceKey_마스킹(monkeypatch):
    from collector.fetch import _mask
    monkeypatch.setenv("DATA_GO_KR_KEY", "SECRET/abc==")
    s = _mask("404 for url: https://x/list?serviceKey=SECRET%2Fabc%3D%3D&pageNo=1 key=SECRET/abc==")
    assert "SECRET" not in s and "serviceKey=***&pageNo=1" in s


def test_keywords_307319(posting_307319):
    from collector.parse import extract_keywords
    kw = extract_keywords(posting_307319)
    assert len(kw) <= 8
    assert "에너지관리기사" in kw and "정보통신" in kw
    for bad in ("취업지원대상자", "국가유공자", "장애인", "보훈", "통신기사", "산업기사"):
        assert not any(bad in k for k in kw)


def test_keywords_사전매칭_경계():
    from collector.parse import extract_keywords
    p = {"title": "정보보안 신입", "qualification_raw": "Python 가능자, SQLD 우대, TOEIC 700 이상, AI 활용",
         "ncs_names": "정보통신", "process_raw": None}
    kw = extract_keywords(p)
    assert "정보통신" in kw
    assert {"Python", "SQLD", "TOEIC", "인공지능", "정보보안"} <= set(kw)
    assert "SQL" not in kw       # SQLD 안의 SQL은 따로 잡지 않는다
    assert extract_keywords({}) == []
