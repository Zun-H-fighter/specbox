"""B-11/B-12: write/delete originals only; intentionally no download endpoint."""
from pathlib import Path
from uuid import uuid4
import re
from .role_b_config import ROOT, setting

ALLOWED = {".pdf", ".png", ".jpg", ".jpeg", ".docx", ".txt"}
MAX_BYTES = 10 * 1024 * 1024
KEY_RE = re.compile(r"^[1-9][0-9]*/[1-9][0-9]*\.(pdf|png|jpg|jpeg|docx|txt)$")

def storage_key(user_id, document_id, ext):
    ext = ext.lower()
    if ext not in ALLOWED:
        raise ValueError("지원하는 파일: PDF, PNG, JPG, DOCX, TXT")
    key = f"{int(user_id)}/{int(document_id)}{ext}"
    if not KEY_RE.fullmatch(key):
        raise ValueError("잘못된 파일 경로")
    return key

def _local_path(key, *, legacy=False):
    """신규 저장은 originals/ 아래, 읽기·삭제만 같은 루트의 이전 경로 호환."""
    if not KEY_RE.fullmatch(key):
        raise ValueError("잘못된 파일 경로")
    root = Path(setting("STORAGE_ROOT", setting("LOCAL_STORAGE_DIR", str(ROOT / ".storage"))))
    if not root.is_absolute():
        root = ROOT / root
    root = root.resolve()
    originals = (root / "originals").resolve()
    if not originals.is_relative_to(root):
        raise ValueError("잘못된 파일 경로")
    resolved = (originals / key).resolve()
    if not resolved.is_relative_to(originals):
        raise ValueError("잘못된 파일 경로")
    if legacy and not resolved.exists():
        old = (root / key).resolve()
        if not old.is_relative_to(root):
            raise ValueError("잘못된 파일 경로")
        if old.is_file():
            return old
    return resolved

def _s3():
    import boto3
    bucket = setting("ORIGINALS_BUCKET", setting("B_S3_BUCKET"))
    if not bucket:
        raise RuntimeError("ORIGINALS_BUCKET 설정이 필요합니다.")
    return boto3.client("s3", region_name=setting("AWS_DEFAULT_REGION", "us-east-1")), bucket

def save_file(user_id, document_id, fileobj, ext):
    key = storage_key(user_id, document_id, ext)
    fileobj.seek(0)
    data = fileobj.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise ValueError("파일은 1 byte 이상, 10 MB 이하여야 합니다.")
    mode = setting("STORAGE_MODE", "local")
    if mode == "local":
        target = _local_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
        try:
            temp.write_bytes(data)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    elif mode == "s3":
        client, bucket = _s3()
        encryption = setting("B_S3_ENCRYPTION")
        if encryption not in {"", "AES256", "aws:kms"}:
            raise ValueError("B_S3_ENCRYPTION must be AES256 or aws:kms")
        kwargs = {"ServerSideEncryption": encryption} if encryption else {}
        if encryption == "aws:kms" and setting("B_KMS_KEY_ID"):
            kwargs["SSEKMSKeyId"] = setting("B_KMS_KEY_ID")
        client.put_object(Bucket=bucket, Key=key, Body=data, **kwargs)
    else:
        raise ValueError("STORAGE_MODE must be local or s3")
    return key

def delete_file(key):
    if not key:
        return
    if not KEY_RE.fullmatch(key):
        raise ValueError("잘못된 파일 경로")
    mode = setting("STORAGE_MODE", "local")
    if mode == "local":
        _local_path(key, legacy=True).unlink(missing_ok=True)
    elif mode == "s3":
        client, bucket = _s3()
        client.delete_object(Bucket=bucket, Key=key)
    else:
        raise ValueError("STORAGE_MODE must be local or s3")
