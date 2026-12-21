"""/applications/{id} 렌더링 (DB 없이 목 커서). 옛 B 화면 테스트의 규칙을 새 화면으로 옮긴 것 + C5 표시 요소."""
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth import current_user_id
from app.main import app


@pytest.fixture
def client():
    app.dependency_overrides[current_user_id] = lambda: 42
    c = TestClient(app, base_url="http://localhost:8000", follow_redirects=False)
    yield c
    app.dependency_overrides.pop(current_user_id, None)
    c.close()


def _render(client, items, required, status="active"):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [
        {"id": 9, "status": status, "posting_id": 8, "user_id": 42},
        {"id": 8, "org_name": "샘플 기관", "title": "가상 공고", "source": "sample", "deadline": date(2099, 1, 1),
         "source_url": "https://example.invalid/", "required_docs": required}]
    cursor.fetchall.side_effect = [items, []]
    txn = MagicMock()
    txn.return_value.__enter__.return_value = cursor
    with patch("app.web_apps.transaction", txn):
        return client.get("/applications/9")


def _item(i, doc_type, rule, state="missing", **kw):
    return {"id": i, "application_id": 9, "doc_type": doc_type, "label": kw.pop("label", doc_type), "rule": rule,
            "origin": kw.pop("origin", "auto"), "optional": kw.pop("optional", 0), "evidence": kw.pop("evidence", None),
            "document_id": None, "document_title": None, "state": state, **kw}


def test_공고가_명시한_조건은_수정_불가_비어있으면_수정_가능(client):
    items = [_item(1, "transcript", '{"issued_within_months": 3}'), _item(2, "certificate", '{"name": "정보처리기사"}'),
             _item(3, "graduation", "{}")]
    required = [{"doc_type": "transcript", "rule": {"issued_within_months": 3}},
                {"doc_type": "certificate", "rule": {"name": "정보처리기사"}}, {"doc_type": "graduation", "rule": {}}]
    r = _render(client, items, required)
    assert r.status_code == 200
    assert "/role-b/applications/9/items/3/rule" in r.text          # 비워 둔 조건: 사용자가 설정 가능
    assert "/role-b/applications/9/items/1/rule" not in r.text      # 공고 명시 조건: 수정 폼 없음
    assert "/role-b/applications/9/items/2/rule" not in r.text


def test_c5_표시요소(client):
    items = [_item(1, "certificate", '{"any_of_names": ["정보처리기사", "AICE"]}', "ready", label="국가기술자격증 사본 (택1)", evidence="- (관련 자격증) 정보처리기사"),
             _item(2, "other", '{"text": "취업지원대상자 증명서"}', "missing", label="취업지원대상자 증명서 (해당자)", optional=1),
             _item(3, "transcript", "{}", "excluded", label="성적증명서"),
             _item(4, "certificate", '{"any_of_names": ["ADsP"]}', "missing", label="ADsP", origin="user")]
    t = _render(client, items, []).text
    assert "필수 2개 중 1개 준비됨" in t and "50%" in t              # 제외·해당자만은 분모에서 뺌
    assert "다음 중 하나: 정보처리기사, AICE" in t                     # any_of_names 표시
    assert "왜 이 서류가 후보인가요?" in t and "- (관련 자격증) 정보처리기사" in t   # evidence 펼치기
    assert "해당자만" in t and "직접 추가" in t and "제외됨" in t
    assert "/applications/9/items/3/restore" in t and "/applications/9/items/1/exclude" in t
    assert "/applications/9/items/3/exclude" not in t                 # 이미 제외된 항목에는 제외 버튼이 없다
    assert "제출서류는 공고문을 기준으로 확인하세요" in t
    assert 'action="/applications/9/items"' in t                      # 항목 추가 폼
    assert "출처: 공공데이터포털" in t


def test_진행중이_아니면_수정_폼_없음(client):
    t = _render(client, [_item(1, "transcript", "{}")], [{"doc_type": "transcript", "rule": {}}], status="submitted").text
    assert 'action="/applications/9/items"' not in t and "/exclude" not in t
