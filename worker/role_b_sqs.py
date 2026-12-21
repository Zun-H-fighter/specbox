"""B dispatch API for a shared worker; standalone poller requires a B-only queue."""
import logging
from app.role_b_config import setting
from app.role_b_jobs import parse_job, B_JOB_TYPES
from worker.notify import dispatch_due
from worker.role_b_document import process_document

def dispatch_b_job(job):
    job_type = job["job_type"]
    payload = job["payload"]
    if job_type == "send_notifications":
        return dispatch_due(force=bool(payload.get("force")), application_id=payload.get("application_id"))
    if job_type == "fail_test":
        raise RuntimeError("fail_test: 의도된 실패 (DLQ 시연)")
    if job_type == "process_document":
        if payload.get("demo_fail") is True:
            if setting("B_ALLOW_DEMO_FAILURE") == "1":
                raise RuntimeError("DLQ demonstration failure")
            raise ValueError("Demo failure is disabled")
        return process_document(payload["user_id"], payload["document_id"])
    raise ValueError("A job must be handled by Role A dispatcher")

def handle(body):
    return dispatch_b_job(parse_job(body))

def main():
    import boto3
    logging.basicConfig(level=logging.INFO)
    url = setting("B_SQS_QUEUE_URL")
    if not url or setting("B_QUEUE_IS_B_ONLY") != "1":
        raise RuntimeError("Standalone poller requires B_SQS_QUEUE_URL and B_QUEUE_IS_B_ONLY=1; shared queue must use team's dispatcher.")
    client = boto3.client("sqs", region_name=setting("AWS_DEFAULT_REGION", "us-east-1"))
    while True:
        response = client.receive_message(QueueUrl=url, MaxNumberOfMessages=1,
                                          WaitTimeSeconds=20, VisibilityTimeout=120,
                                          MessageSystemAttributeNames=["ApproximateReceiveCount"])
        for msg in response.get("Messages", []):
            try:
                job = parse_job(msg["Body"])
                if job["job_type"] not in B_JOB_TYPES:
                    # Defensive: never acknowledge or intentionally redrive A messages.
                    logging.error("Non-B job in B-only queue. Stopping; shared dispatcher required.")
                    client.change_message_visibility(QueueUrl=url, ReceiptHandle=msg["ReceiptHandle"], VisibilityTimeout=0)
                    return
                dispatch_b_job(job)
                client.delete_message(QueueUrl=url, ReceiptHandle=msg["ReceiptHandle"])
            except Exception:
                logging.exception("처리 실패: 메시지를 삭제하지 않습니다. Receive count=%s",
                                  msg.get("Attributes", {}).get("ApproximateReceiveCount", "?"))

if __name__ == "__main__":
    main()
