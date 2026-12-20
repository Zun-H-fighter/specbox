"""ASGI smoke tests with mock DB. No actual user data or AWS requests."""
import importlib.util
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

HAS_WEB = all(importlib.util.find_spec(m) for m in ("fastapi","jinja2","httpx","multipart"))

@unittest.skipUnless(HAS_WEB,"Install requirements-role-b.txt (including httpx) to test web")
class WebTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from app.role_b import app, current_user
        self.app = app
        self.dep = current_user
        app.dependency_overrides[current_user] = lambda: 42
        self.addCleanup(app.dependency_overrides.pop, current_user, None)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_health_and_openapi(self):
        self.assertEqual(self.client.get("/health").json()["module"],"role-b")
        schema=self.client.get("/openapi.json").json()
        self.assertIn("/role-b/applications/{app_id}/items/{item_id}/rule", schema["paths"])
        self.assertIn("/vault/{doc_id}/process",schema["paths"])

    def test_old_posting_url_redirects(self):
        """화면을 /applications/{id}·/postings/{id}로 합쳤다(P0-C5). 옛 주소는 지원 건 유무에 따라 보낸다.
        체크리스트 렌더링 규칙(공고가 명시한 조건은 수정 불가)은 tests/test_application_page.py에서 검증."""
        for row, target in (({"id": 9}, "/applications/9"), (None, "/postings/8")):
            cursor=MagicMock()
            cursor.fetchone.return_value=row
            txn=MagicMock()
            txn.return_value.__enter__.return_value=cursor
            with patch("app.role_b.transaction",txn):
                result=self.client.get("/role-b/postings/8",follow_redirects=False)
            self.assertEqual(result.status_code,303)
            self.assertEqual(result.headers["location"],target)

    def _rule_request(self, official):
        cursor=MagicMock()
        cursor.fetchone.return_value={"required_docs":[{"doc_type":"transcript","rule":official}]}
        cursor.fetchall.return_value=[{"id":1,"doc_type":"transcript","rule":official,"state":"missing"}]
        txn=MagicMock()
        txn.return_value.__enter__.return_value=cursor
        with patch("app.role_b.transaction",txn),patch("app.role_b.lock_user"),patch("app.role_b.get_owned",return_value={"status":"active","posting_id":8}),patch("app.role_b.reconcile") as rebuild:
            res=self.client.post("/role-b/applications/9/items/1/rule",data={"months":"3"},follow_redirects=False)
        return res,cursor,rebuild

    def test_rule_post_updates_only_checklist(self):
        res,cursor,rebuild=self._rule_request({})
        self.assertEqual(res.status_code,303)
        updates=[c.args for c in cursor.execute.call_args_list if c.args[0].strip().startswith("UPDATE")]
        self.assertEqual(len(updates),1)
        self.assertTrue(updates[0][0].startswith("UPDATE checklist_items"))
        self.assertIn("issued_within_months",updates[0][1][0])
        self.assertEqual(rebuild.call_count,2)

    def test_rule_post_blocks_official_override(self):
        res,cursor,_=self._rule_request({"issued_within_months":1})
        self.assertEqual(res.status_code,403)
        self.assertFalse(any(c.args[0].strip().startswith("UPDATE") for c in cursor.execute.call_args_list))
