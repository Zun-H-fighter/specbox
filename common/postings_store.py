"""공고 원문 버킷(specbox-postings) 읽기·쓰기. STORAGE_MODE=local|s3.

수집기가 쓰고 Worker가 읽는 JSON 전용이다. 서류 원본(originals 버킷)은 여기서 다루지 않는다
(원본 다운로드 함수는 만들지 않는다 — SPEC 4-B P0-B2).
local: <STORAGE_ROOT 기본 ./.storage>/postings/<key>,  s3: POSTINGS_BUCKET 버킷의 <key>
"""
import json
import os
from pathlib import Path


def _s3():
    import boto3
    return boto3.client("s3", region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))


def _local_path(key: str) -> Path:
    root = Path(os.environ.get("STORAGE_ROOT") or Path(__file__).resolve().parent.parent / ".storage")
    return root / "postings" / key


def put_json(key: str, obj) -> None:
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    if os.environ.get("STORAGE_MODE", "local") == "s3":
        _s3().put_object(Bucket=os.environ["POSTINGS_BUCKET"], Key=key, Body=body,
                         ContentType="application/json")
        return
    path = _local_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)


def get_json(key: str, default=None):
    """없는 키는 default (첫 수집에는 state/known_sn.json이 없다). 그 외 오류는 그대로 던진다."""
    if os.environ.get("STORAGE_MODE", "local") == "s3":
        from botocore.exceptions import ClientError
        try:
            r = _s3().get_object(Bucket=os.environ["POSTINGS_BUCKET"], Key=key)
        except ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                return default
            raise
        return json.loads(r["Body"].read())
    path = _local_path(key)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
