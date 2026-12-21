import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from datetime import date
from app.storage import save_file,delete_file,storage_key,MAX_BYTES
from worker.notify import planned_deadlines,reminder_date
from worker.role_b_sqs import handle
from app.role_b_jobs import make_job

class StorageTests(unittest.TestCase):
    def test_save_delete(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{"STORAGE_ROOT":root,"STORAGE_MODE":"local"}):
            key=save_file(1,2,io.BytesIO(b"demo"),".PDF")
            self.assertEqual(key,"1/2.pdf")
            self.assertEqual((Path(root)/"originals"/key).read_bytes(),b"demo")
            delete_file(key)
            self.assertFalse((Path(root)/"originals"/key).exists())
    def test_limits(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,{"STORAGE_ROOT":root,"STORAGE_MODE":"local"}):
            for data in (b"", b"x"*(MAX_BYTES+1)):
                with self.assertRaises(ValueError):
                    save_file(1,2,io.BytesIO(data),".txt")
            with self.assertRaises(ValueError):
                storage_key(1,2,".exe")
            with self.assertRaises(ValueError):
                delete_file("../bad.txt")

class NotificationTests(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(planned_deadlines(date(2026,12,22),date(2026,12,19)),
                         {"deadline_d3":date(2026,12,19),"deadline_d1":date(2026,12,21)})
        self.assertEqual(planned_deadlines(None,date(2026,12,19)),{})
        self.assertIsNone(reminder_date(date(2026,12,20),date(2026,12,19)))
        self.assertEqual(reminder_date(date(2026,12,22),date(2026,12,19)),date(2026,12,20))
    def test_sqs(self):
        with patch("worker.role_b_sqs.dispatch_due",return_value=2):
            self.assertEqual(handle(json.dumps(make_job("send_notifications"))),2)
        with patch.dict(os.environ,{"B_ALLOW_DEMO_FAILURE":"1"}):
            with self.assertRaises(RuntimeError):
                handle(json.dumps(make_job("process_document", {"demo_fail": True})))
        with self.assertRaises(ValueError):
            handle('{"kind":"unknown"}')
