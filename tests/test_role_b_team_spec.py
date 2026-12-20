import io
import json
import os
from datetime import date
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, MagicMock
from app.checklist import match_items, normalize_user_rule, judge_item
from app.role_b_jobs import make_job, parse_job, queue_document
from app.storage import save_file
from worker.role_b_document import verify_original, process_document
from worker.role_b_sqs import handle
from worker.notify import reschedule_reissue

class UserRuleTests(unittest.TestCase):
    def test_validate(self):
        self.assertEqual(normalize_user_rule("transcript", {"issued_within_months":3}), {"issued_within_months":3})
        self.assertEqual(normalize_user_rule("certificate", {"name":" 정보처리기사 "}), {"name":"정보처리기사"})
        self.assertEqual(normalize_user_rule("english_speaking", {"any_of":[{"test":"OPIC","min":"im2"},{"test":"TOEIC Speaking","min":"IM3"}]}),
                         {"any_of":[{"test":"OPIc","min":"IM2"},{"test":"TOEIC_SPEAKING","min":"IM3"}]})
        self.assertEqual(normalize_user_rule("english_score", {"any_of":[{"test":"TOEIC","min":"700"}]}),
                         {"any_of":[{"test":"TOEIC","min":700}]})
        self.assertEqual(normalize_user_rule("transcript", {}), {})
    def test_reject_invalid_rules(self):
        for kind, rule in [
            ("transcript", {"issued_within_months":0}),
            ("transcript", {"issued_within_months":True}),
            ("certificate", {"name":""}),
            ("english_score", {"any_of":[{"test":"TOEIC","min":"NaN"}]}),
            ("english_score", {"any_of":[{"test":"OPIC","min":"IM2"}]}),
            ("resume", {"name":"invalid"})
        ]:
            with self.subTest(kind=kind, rule=rule), self.assertRaises(ValueError):
                normalize_user_rule(kind,rule)
    def test_override_persists_and_affects_judgment(self):
        source=[{"doc_type":"transcript","rule":{}}]
        row={"id":10,"doc_type":"transcript","rule":'{"issued_within_months":3}'}
        item, existing, effective=match_items(source,[row])[0]
        self.assertEqual(existing["id"],10)
        self.assertEqual(item["rule"],{})
        self.assertEqual(effective,{"issued_within_months":3})
        docs=[{"id":1,"doc_type":"transcript","issued_on":date(2026,8,1)}]
        self.assertEqual(judge_item({"doc_type":item["doc_type"],"rule":effective},docs,date(2026,12,19)),("reissue_needed",1))
    def test_official_rule_takes_priority(self):
        source=[{"doc_type":"transcript","rule":{"issued_within_months":1}}]
        row={"id":10,"doc_type":"transcript","rule":'{"issued_within_months":3}'}
        _, existing, effective=match_items(source,[row])[0]
        self.assertIsNone(existing)
        self.assertEqual(effective,{"issued_within_months":1})
    def test_duplicate_types_match_explicit_before_override(self):
        explicit={"doc_type":"transcript","rule":{"issued_within_months":3}}
        blank={"doc_type":"transcript","rule":{}}
        rows=[{"id":2,"doc_type":"transcript","rule":{"issued_within_months":3}},
              {"id":3,"doc_type":"transcript","rule":{"issued_within_months":6}}]
        mapped=match_items([blank,explicit],rows)
        self.assertEqual([x[1]["id"] for x in mapped],[3,2])
        self.assertEqual(mapped[0][2],{"issued_within_months":6})

class JobTests(unittest.TestCase):
    def test_envelope(self):
        msg=make_job("process_document",{"user_id":1,"document_id":2})
        self.assertEqual(set(msg),{"job_type","payload","requested_at","attempt"})
        self.assertTrue(msg["requested_at"].endswith("Z"))
        self.assertEqual(msg["attempt"],1)
        self.assertEqual(parse_job(json.dumps(msg)),msg)
    def test_old_envelope_and_a_jobs_rejected_by_b(self):
        with self.assertRaises(ValueError):
            parse_job('{"kind":"send_notifications"}')
        with self.assertRaises(ValueError):
            handle(json.dumps(make_job("recommend_batch",{"posting_ids":[1]})))
    def test_dispatch_document(self):
        with patch("worker.role_b_sqs.process_document", return_value={"status":"processed"}) as process:
            self.assertEqual(handle(json.dumps(make_job("process_document",{"user_id":1,"document_id":2}))), {"status":"processed"})
            process.assert_called_once_with(1,2)
    def test_queue_mode(self):
        with patch.dict(os.environ,{"QUEUE_MODE":"local"}), patch("app.role_b_jobs.enqueue") as publish:
            queue_document(1,2)
            publish.assert_called_once_with("process_document",{"user_id":1,"document_id":2})
        with patch.dict(os.environ,{"QUEUE_MODE":"sqs"}), patch("app.role_b_jobs.enqueue",return_value="abc") as publish:
            self.assertEqual(queue_document(1,2),"abc")
            publish.assert_called_once_with("process_document",{"user_id":1,"document_id":2})
    def test_worker_read_local(self):
        with TemporaryDirectory() as root, patch.dict(os.environ,{"STORAGE_MODE":"local","STORAGE_ROOT":root}):
            key=save_file(1,2,io.BytesIO(b"fake document"),".txt")
            self.assertEqual(verify_original(key,1,2),13)
            with self.assertRaises(ValueError):
                verify_original(key,9,2)
            with self.assertRaises(FileNotFoundError):
                verify_original("1/3.txt",1,3)
    def test_worker_verify_s3_mock(self):
        body=io.BytesIO(b"abc")
        client=MagicMock()
        client.get_object.return_value={"Body":body}
        with patch.dict(os.environ,{"STORAGE_MODE":"s3"}),patch("worker.role_b_document._s3",return_value=(client,"fake-bucket")):
            self.assertEqual(verify_original("1/2.txt",1,2),3)
            self.assertTrue(body.closed)
            client.get_object.assert_called_once_with(Bucket="fake-bucket",Key="1/2.txt")
    def test_process_document_rebuilds(self):
        cursor=MagicMock()
        cursor.fetchone.side_effect=[{"id":1},{"s3_key":"1/2.pdf","link_url":None}]
        txn=MagicMock()
        txn.return_value.__enter__.return_value=cursor
        with patch("worker.role_b_document.transaction",txn),patch("worker.role_b_document.inspect_original",return_value={"size_bytes":3}) as verify,patch("worker.role_b_document.persist_metadata",return_value=True),patch("worker.role_b_document.rebuild_active") as rebuild:
            self.assertEqual(process_document(1,2)["status"],"processed")
            verify.assert_called_once_with("1/2.pdf",1,2)
            rebuild.assert_called_once_with(cursor,1)

class RescheduleTests(unittest.TestCase):
    def test_valid_reissue_date(self):
        cursor=MagicMock()
        cursor.fetchone.side_effect=[{"id":8},None]
        app={"id":1,"user_id":2,"deadline":date(2026,12,30),"status":"active"}
        reschedule_reissue(cursor,app,date(2026,12,23),date(2026,12,19))
        query,params=cursor.execute.call_args.args
        self.assertIn("INSERT INTO notifications",query)
        self.assertEqual(params[-1],"1:reissue_reminder:2026-12-23")
    def test_reject_invalid_reissue_date(self):
        cursor=MagicMock()
        app={"id":1,"user_id":2,"deadline":date(2026,12,20),"status":"active"}
        with self.assertRaises(ValueError):
            reschedule_reissue(cursor,app,date(2026,12,20),date(2026,12,19))
        cursor.execute.assert_not_called()
