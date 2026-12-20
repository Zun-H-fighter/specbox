"""작업 큐 발행. QUEUE_MODE=local|sqs. 메시지 형식은 docs/SPEC.md 3-5절.

local: <STORAGE_ROOT 기본 ./.storage>/queue/jobs.jsonl 에 한 줄씩 추가 (Worker `--once`가 읽어 처리)
sqs:   SQS_QUEUE_URL 큐로 send_message
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def local_queue_path() -> Path:
    root = Path(os.environ.get("STORAGE_ROOT") or Path(__file__).resolve().parent.parent / ".storage")
    return root / "queue" / "jobs.jsonl"


def send_job(job_type: str, payload: dict) -> dict:
    msg = {"job_type": job_type, "payload": payload,
           "requested_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "attempt": 1}
    body = json.dumps(msg, ensure_ascii=False)
    if os.environ.get("QUEUE_MODE", "local") == "sqs":
        import boto3
        boto3.client("sqs", region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1")).send_message(
            QueueUrl=os.environ["SQS_QUEUE_URL"], MessageBody=body)
    else:
        path = local_queue_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(body + "\n")
    return msg
