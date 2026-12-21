"""B 담당 작업(서류 처리·알림 발송)과 시연용 실패 작업을 Worker 핸들러 형식 `(payload, conn)`으로 연결한다.
실제 로직은 worker/role_b_document.py, worker/notify.py (각자 DB 트랜잭션을 연다). 예외는 삼키지 않는다."""
from worker.jobs.notify import send_due
from app.role_b_config import setting
from worker.role_b_document import process_document as _process_document


def process_document(payload: dict, conn) -> dict:
    if payload.get("demo_fail") is True:
        if setting("B_ALLOW_DEMO_FAILURE") == "1":
            raise RuntimeError("DLQ demonstration failure")
        raise ValueError("Demo failure is disabled")
    return _process_document(payload["user_id"], payload["document_id"])


def send_notifications(payload: dict, conn) -> dict:
    """오늘(KST) 보낼 알림을 보낸다. 09:00 KST 전에는 0건(시연 때 payload {"force": true}로 무시).
    payload {"application_id": N}이면 그 지원 건 알림만."""
    sent = send_due(force=bool(payload.get("force")), application_id=payload.get("application_id"))
    print(f"[notify] sent={sent}")
    return {"sent": sent}


def fail_test(payload: dict, conn) -> dict:
    """DLQ 시연용(P1-B6): 일부러 실패한다. 큐가 3번 받으면 DLQ로 보낸다(SQS maxReceiveCount=3)."""
    raise RuntimeError("fail_test: 의도된 실패 (DLQ 시연)")
