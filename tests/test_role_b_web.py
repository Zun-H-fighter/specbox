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

    def test_posting_renders_editable_vs_official(self):
        cursor=MagicMock()
        cursor.fetchone.side_effect=[
            {"id":8,"company":"샘플 기업","title":"가상 공고","source":"sample",
             "deadline":date(2027,1,1),"url":"https://example.invalid/",
             "required_docs":[{"doc_type":"transcript","rule":{}},{"doc_type":"certificate","rule":{"name":"정보처리기사"}}]},
            {"id":9,"status":"active"}]
        cursor.fetchall.side_effect=[
            [{"id":1,"doc_type":"transcript","rule":'{"issued_within_months":3}',"state":"missing","document_title":None},
             {"id":2,"doc_type":"certificate","rule":'{"name":"정보처리기사"}',"state":"missing","document_title":None}],
            []]
        txn=MagicMock()
        txn.return_value.__enter__.return_value=cursor
        with patch("app.role_b.transaction",txn):
            result=self.client.get("/role-b/postings/8")
        self.assertEqual(result.status_code,200)
        self.assertIn("/role-b/applications/9/items/1/rule",result.text)
        self.assertNotIn("/role-b/applications/9/items/2/rule",result.text)
        self.assertIn('value="3"',result.text)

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
