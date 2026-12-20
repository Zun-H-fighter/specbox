"""Opt-in real DB integration test; inserts only temporary sample rows, then rolls back."""
import os
import json
import unittest
from uuid import uuid4
from datetime import timedelta
from app.role_b_config import today_kst
from app.role_b_db import transaction
from app.checklist import reconcile, rebuild_active

class RollbackDemo(Exception):
    pass

@unittest.skipUnless(os.environ.get("B_TEST_MYSQL")=="1","MySQL integration explicitly opt-in")
class MySQLTests(unittest.TestCase):
    def test_reconcile_and_dedup(self):
        today=today_kst()
        tag=uuid4().hex
        try:
            with transaction() as cur:
                cur.execute("INSERT INTO users(email,name) VALUES (%s,'B test')",(tag+"@example.invalid",))
                uid=cur.lastrowid
                required=[{"doc_type":"resume","rule":{}},{"doc_type":"other","rule":{"text":"manual"}}]
                cur.execute("""INSERT INTO postings(source,source_id,org_name,title,deadline,required_docs,raw_json)
                               VALUES ('sample',%s,'B test','B test',%s,%s,'{}')""",(int(tag[:8],16),today+timedelta(days=3),json.dumps(required)))
                pid=cur.lastrowid
                cur.execute("INSERT INTO applications(user_id,posting_id) VALUES (%s,%s)",(uid,pid))
                aid=cur.lastrowid
                reconcile(cur,aid)
                cur.execute("SELECT id,doc_type,state FROM checklist_items WHERE application_id=%s ORDER BY id",(aid,))
                initial=cur.fetchall()
                self.assertEqual([r["state"] for r in initial],["missing","missing"])
                cur.execute("UPDATE checklist_items SET state='ready' WHERE id=%s",(initial[1]["id"],))
                cur.execute("INSERT INTO documents(user_id,doc_type,title,link_url) VALUES (%s,'resume','fake',NULL)",(uid,))
                did=cur.lastrowid
                rebuild_active(cur,uid)
                reconcile(cur,aid)
                cur.execute("SELECT id,state,document_id FROM checklist_items WHERE application_id=%s ORDER BY id",(aid,))
                rows=cur.fetchall()
                self.assertEqual([r["id"] for r in rows],[r["id"] for r in initial])
                self.assertEqual([r["state"] for r in rows],["ready","ready"])
                self.assertEqual(rows[0]["document_id"],did)
                cur.execute("SELECT COUNT(*) AS n FROM notifications WHERE application_id=%s",(aid,))
                self.assertEqual(cur.fetchone()["n"],2)
                raise RollbackDemo()
        except RollbackDemo:
            pass

    def test_personal_rules_are_isolated_and_survive_rebuild(self):
        today=today_kst()
        tag=uuid4().hex
        try:
            with transaction() as cur:
                users=[]
                for idx in range(2):
                    cur.execute("INSERT INTO users(email,name) VALUES (%s,'B test')",(f"{tag}-{idx}@example.invalid",))
                    users.append(cur.lastrowid)
                required=[{"doc_type":"transcript","rule":{}}]
                cur.execute("""INSERT INTO postings(source,source_id,org_name,title,deadline,required_docs,raw_json)
                               VALUES ('sample',%s,'B test','B test',%s,%s,'{}')""",
                            (int(tag[:8],16),today+timedelta(days=7),json.dumps(required)))
                pid=cur.lastrowid
                apps=[]
                for uid in users:
                    cur.execute("INSERT INTO applications(user_id,posting_id) VALUES (%s,%s)",(uid,pid))
                    apps.append(cur.lastrowid)
                    reconcile(cur,apps[-1])
                cur.execute("SELECT id FROM checklist_items WHERE application_id=%s",(apps[0],))
                item_id=cur.fetchone()["id"]
                cur.execute("UPDATE checklist_items SET `rule`=%s WHERE id=%s",
                            (json.dumps({"issued_within_months":3}),item_id))
                for aid in apps:
                    reconcile(cur,aid)
                cur.execute("SELECT id,`rule` FROM checklist_items WHERE application_id=%s",(apps[0],))
                changed=cur.fetchone()
                self.assertEqual(changed["id"],item_id)
                self.assertEqual(json.loads(changed["rule"]),{"issued_within_months":3})
                cur.execute("SELECT `rule` FROM checklist_items WHERE application_id=%s",(apps[1],))
                self.assertEqual(json.loads(cur.fetchone()["rule"]),{})
                cur.execute("SELECT required_docs FROM postings WHERE id=%s",(pid,))
                self.assertEqual(json.loads(cur.fetchone()["required_docs"]),required)
                raise RollbackDemo()
        except RollbackDemo:
            pass
