"""Processing worker only: verifies an original and refreshes active checklists.
No OCR, no file serving, and no sensitive document contents in logs.
"""
from app.role_b_config import setting
from app.role_b_db import transaction
from app.checklist import rebuild_active
from app.storage import KEY_RE, MAX_BYTES, _local_path, _s3

def validate_ids(user_id, document_id):
    if type(user_id) is not int or type(document_id) is not int or min(user_id, document_id) < 1:
        raise ValueError("user_id and document_id must be positive integers")

def verify_original(key, user_id, document_id):
    validate_ids(user_id, document_id)
    if not KEY_RE.fullmatch(str(key)) or not key.startswith(f"{user_id}/{document_id}."):
        raise ValueError("Document storage key does not match its owner")
    mode = setting("STORAGE_MODE", "local")
    if mode == "local":
        with _local_path(key).open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
    elif mode == "s3":
        client, bucket = _s3()
        result = client.get_object(Bucket=bucket, Key=key)
        stream = result["Body"]
        try:
            # Read only in Processing; never log or return file contents.
            data = stream.read(MAX_BYTES + 1)
        finally:
            stream.close()
    else:
        raise ValueError("STORAGE_MODE must be local or s3")
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Original file missing, empty or too large")
    return len(data)

def process_document(user_id, document_id):
    validate_ids(user_id, document_id)
    with transaction() as cur:
        # An uploaded document may be deleted before its queued job runs.
        cur.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (user_id,))
        if not cur.fetchone():
            return {"status": "skipped_deleted_user"}
        cur.execute("SELECT s3_key,link_url FROM documents WHERE id=%s AND user_id=%s FOR UPDATE",
                    (document_id, user_id))
        row = cur.fetchone()
        if not row:
            return {"status": "skipped_deleted_document"}
        if row["s3_key"]:
            verify_original(row["s3_key"], user_id, document_id)
        elif not row["link_url"]:
            raise ValueError("Document has no original or portfolio link")
        rebuild_active(cur, user_id)
    return {"status": "processed"}
