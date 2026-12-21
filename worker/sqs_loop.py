"""SQS 폴링 루프 (QUEUE_MODE=sqs, Processing VPC의 Worker ASG에서 상주 실행).

- 성공한 메시지만 삭제한다. 실패하면 삭제하지 않고 로그만 남긴다 → 가시성 타임아웃 뒤 재전달, 최대 수신 3회 초과 시 SQS가 DLQ로 옮긴다.
  (예외를 삼켜 '성공'으로 처리하지 않는다.) 실패 메시지는 10초 뒤 다시 보이도록 줄여서, 재시도·DLQ 시연이 몇 분 안에 끝나게 한다.
- 메시지마다 DB 연결을 새로 연다(상주 프로세스가 오래된 연결을 들고 있다가 끊기는 일을 피함).
- SIGTERM(ASG 축소·종료)을 받으면 처리 중인 메시지를 끝낸 뒤 멈춘다.
- 로그에는 job_type·결과·수신 횟수만 남긴다(payload·URL·비밀값은 찍지 않는다).
"""
import json
import os
import signal
import sys
import time

from app.db import get_conn
from worker.main import dispatch

RETRY_DELAY_SEC = 10
_stop = False


def _on_term(signum, frame) -> None:
    global _stop
    _stop = True
    print("[worker] 종료 신호 받음 — 처리 중인 메시지를 끝내고 멈춥니다", flush=True)


def handle_message(sqs, queue_url: str, m: dict, conn_factory=get_conn) -> bool:
    """메시지 1건 처리. 성공하면 삭제하고 True, 실패하면 삭제하지 않고 False."""
    receives = m.get("Attributes", {}).get("ApproximateReceiveCount", "?")
    started = time.time()
    job_type = "?"
    try:
        msg = json.loads(m["Body"])
        job_type = msg.get("job_type", "?") if isinstance(msg, dict) else "?"
        conn = conn_factory()
        try:
            dispatch(msg, conn)
        finally:
            conn.close()
    except Exception as e:                                           # noqa: BLE001  메시지는 큐에 남기고 다음으로
        print(f"[worker] job_type={job_type} FAIL receives={receives} error={type(e).__name__}: {str(e)[:200]}", flush=True)
        try:
            sqs.change_message_visibility(QueueUrl=queue_url, ReceiptHandle=m["ReceiptHandle"], VisibilityTimeout=RETRY_DELAY_SEC)
        except Exception as e2:                                      # noqa: BLE001  못 줄여도 기본 가시성 뒤 재전달되므로 치명적이지 않다
            print(f"[worker] 가시성 조정 실패: {type(e2).__name__}", flush=True)
        return False
    sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=m["ReceiptHandle"])
    print(f"[worker] job_type={job_type} ok receives={receives} elapsed={time.time() - started:.2f}s", flush=True)
    return True


def poll_once(sqs, queue_url: str, wait_seconds: int = 20, conn_factory=get_conn) -> int:
    """한 번 수신해 온 메시지들을 처리하고 처리(성공)한 건수를 돌려준다."""
    resp = sqs.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=5, WaitTimeSeconds=wait_seconds,
                               AttributeNames=["ApproximateReceiveCount"])
    done = 0
    for m in resp.get("Messages", []):
        if handle_message(sqs, queue_url, m, conn_factory):
            done += 1
        if _stop:
            break
    return done


def run_poll() -> None:
    import boto3
    queue_url = os.environ["SQS_QUEUE_URL"]
    sqs = boto3.client("sqs", region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))
    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)
    print("[worker] SQS 폴링 시작", flush=True)
    while not _stop:
        try:
            poll_once(sqs, queue_url)
        except Exception as e:                                       # noqa: BLE001  수신 자체가 실패(네트워크 등): 잠시 쉬고 계속
            print(f"[worker] 수신 오류 {type(e).__name__}: {str(e)[:200]}", flush=True)
            time.sleep(5)
    print("[worker] 종료", flush=True)
