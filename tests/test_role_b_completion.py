import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from app.role_b_jobs import enqueue, make_job
from app.storage import save_file
from worker.role_b_document import inspect_original, persist_metadata
from worker.role_b_sqs import dispatch_b_job

class CompletionTests(unittest.TestCase):
    def test_pdf_validation(self):
        from pypdf import PdfWriter
        writer=PdfWriter()
        writer.add_blank_page(width=100,height=100)
        writer.add_blank_page(width=100,height=100)
        stream=io.BytesIO()
        writer.write(stream)
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{"STORAGE_ROOT":root,"STORAGE_MODE":"local"}):
            key=save_file(1,1,stream,".pdf")
            info=inspect_original(key,1,1)
            self.assertEqual(info["pdf_pages"],2)
            self.assertEqual(info["size_bytes"],len(stream.getvalue()))
            self.assertTrue((Path(root)/"originals"/key).exists())
            bad=save_file(1,2,io.BytesIO(b"invalid"),".pdf")
            with self.assertRaises(ValueError):
                inspect_original(bad,1,2)

    def test_metadata_persistence(self):
        cur=MagicMock()
        cur.fetchone.return_value={"1":1}
        self.assertTrue(persist_metadata(cur,1,2,{"size_bytes":10,"extension":".pdf","pdf_pages":1}))
        self.assertIn("UPDATE documents SET processing_metadata",cur.execute.call_args.args[0])
        self.assertEqual(cur.execute.call_args.args[1][1:],(2,1))

    def test_shared_local_queue_and_fail_test(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{"STORAGE_ROOT":root,"QUEUE_MODE":"local"}):
            self.assertEqual(enqueue("fail_test",{})["job_type"],"fail_test")
            self.assertIn("fail_test",(Path(root)/"queue/jobs.jsonl").read_text())
        with self.assertRaises(RuntimeError):
            dispatch_b_job(make_job("fail_test"))

    def test_shared_cookie_and_vault_new_form(self):
        from fastapi.testclient import TestClient
        from app.role_b import app, current_user
        cur=MagicMock()
        txn=MagicMock()
        txn.return_value.__enter__.return_value=cur
        cur.fetchall.return_value=[]
        with TestClient(app) as client:
            denied=client.get("/vault",follow_redirects=False)
            self.assertEqual(denied.status_code,303)
            self.assertEqual(denied.headers["location"],"/users")
            app.dependency_overrides[current_user]=lambda: 1
            try:
                with patch("app.role_b.transaction",txn),patch("app.role_b.user_row",return_value={"id":1,"name":"테스트"}):
                    listing=client.get("/vault")
                    self.assertEqual(listing.status_code,200)
                    self.assertIn("/vault?new=1",listing.text)
                    self.assertNotIn('id="document-form"',listing.text)
                    form=client.get("/vault?new=1")
                    self.assertEqual(form.status_code,200)
                    self.assertIn('id="document-form"',form.text)
            finally:
                app.dependency_overrides.pop(current_user,None)

    def test_legacy_file_still_readable(self):
        from worker.role_b_document import verify_original
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{"STORAGE_ROOT":root,"STORAGE_MODE":"local"}):
            old=Path(root)/"1/2.txt"
            old.parent.mkdir()
            old.write_bytes(b"old")
            self.assertEqual(verify_original("1/2.txt",1,2),3)
            new=save_file(1,3,io.BytesIO(b"new"),".txt")
            self.assertTrue((Path(root)/"originals"/new).exists())

    def test_shared_b_handlers_preserve_notification_options(self):
        from worker.jobs import b_jobs
        with patch("worker.jobs.b_jobs.send_due",return_value=1) as send:
            self.assertEqual(b_jobs.send_notifications({"force":True,"application_id":9},None),{"sent":1})
            send.assert_called_once_with(force=True,application_id=9)

    def test_migration_only_runs_when_column_missing(self):
        from scripts.migrate_role_b import migrate
        cursor=MagicMock()
        txn=MagicMock()
        txn.return_value.__enter__.return_value=cursor
        with patch("scripts.migrate_role_b.transaction",txn):
            cursor.fetchone.return_value=None
            self.assertTrue(migrate())
            self.assertIn("ADD COLUMN processing_metadata",cursor.execute.call_args.args[0])
            cursor.reset_mock()
            cursor.fetchone.return_value={"1":1}
            self.assertFalse(migrate())
            self.assertEqual(cursor.execute.call_count,1)

    def test_s3_uses_bucket_default_encryption(self):
        client=MagicMock()
        with patch.dict(os.environ,{"STORAGE_MODE":"s3","B_S3_ENCRYPTION":""}),patch("app.storage._s3",return_value=(client,"test-bucket")):
            self.assertEqual(save_file(1,2,io.BytesIO(b"demo"),".txt"),"1/2.txt")
        client.put_object.assert_called_once_with(Bucket="test-bucket",Key="1/2.txt",Body=b"demo")

    def test_shared_worker_acknowledges_only_success(self):
        import json
        from worker.main import HANDLERS, run_sqs_once
        self.assertTrue({"ingest_postings","recommend_batch","process_document","send_notifications","fail_test"}.issubset(HANDLERS))
        client=MagicMock()
        connection=MagicMock()
        with patch("worker.main.get_conn",return_value=connection):
            client.receive_message.return_value={"Messages":[{"Body":json.dumps(make_job("fail_test")),"ReceiptHandle":"bad"}]}
            with self.assertLogs(level="ERROR"):
                run_sqs_once(client,"demo")
            client.delete_message.assert_not_called()
            connection.rollback.assert_called_once()
            client.receive_message.return_value={"Messages":[{"Body":json.dumps(make_job("send_notifications")),"ReceiptHandle":"good"}]}
            with patch.dict(HANDLERS,{"send_notifications":MagicMock()}):
                run_sqs_once(client,"demo")
            client.delete_message.assert_called_once_with(QueueUrl="demo",ReceiptHandle="good")
