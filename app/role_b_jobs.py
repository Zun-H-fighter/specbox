"""Shared team SQS envelope. B publishes only B job types."""
from datetime import datetime, timezone
import json
from .role_b_config import setting

B_JOB_TYPES = frozenset({"process_document", "send_notifications", "fail_test"})
ALL_JOB_TYPES = B_JOB_TYPES | {"ingest_postings", "collect_postings", "recommend_batch"}

def make_job(job_type, payload=None):
    if job_type not in ALL_JOB_TYPES:
        raise ValueError("Unknown job_type")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    return {"job_type": job_type, "payload": payload,
            "requested_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "attempt": 1}

def parse_job(body):
    job = json.loads(body)
    if not isinstance(job, dict) or set(job) != {"job_type", "payload", "requested_at", "attempt"}:
        raise ValueError("Job must contain job_type, payload, requested_at, attempt")
    if not isinstance(job["job_type"], str) or job["job_type"] not in ALL_JOB_TYPES or not isinstance(job["payload"], dict):
        raise ValueError("Invalid job_type or payload")
    if type(job["attempt"]) is not int or job["attempt"] < 1:
        raise ValueError("attempt must be a positive integer")
    if not isinstance(job["requested_at"], str) or not job["requested_at"].endswith("Z") or "T" not in job["requested_at"]:
        raise ValueError("requested_at must be UTC ISO 8601")
    try:
        datetime.fromisoformat(job["requested_at"].replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("requested_at must be UTC ISO 8601") from None
    return job

def job_mode():
    mode = setting("QUEUE_MODE") or setting("B_DOCUMENT_JOB_MODE", "local")
    if mode not in {"local", "sqs"}:
        raise ValueError("QUEUE_MODE must be local or sqs")
    return mode

def enqueue(job_type, payload=None):
    if job_type not in B_JOB_TYPES:
        raise ValueError("Role B cannot publish Role A jobs")
    job = make_job(job_type, payload)
    mode = job_mode()
    if mode == "local":
        from common.jobs_queue import send_job
        return send_job(job_type, job["payload"])
    if setting("SQS_QUEUE_URL") and setting("QUEUE_MODE") == "sqs":
        from common.jobs_queue import send_job
        return send_job(job_type, job["payload"])
    # Compatibility with the old B-only lab queue.
    url = setting("SQS_QUEUE_URL") or setting("B_SQS_QUEUE_URL")
    if not url:
        raise RuntimeError("SQS_QUEUE_URL 설정 필요")
    import boto3
    client = boto3.client("sqs", region_name=setting("AWS_DEFAULT_REGION", "us-east-1"))
    response = client.send_message(QueueUrl=url, MessageBody=json.dumps(job, ensure_ascii=False))
    return response["MessageId"]

def queue_document(user_id, document_id):
    return enqueue("process_document", {"user_id": user_id, "document_id": document_id})
