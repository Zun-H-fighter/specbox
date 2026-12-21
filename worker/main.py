"""Worker 진입점. `python -m worker.main --once`: 로컬 큐에 쌓인 작업을 (후속 작업 포함) 모두 처리하고 끝낸다.

핸들러가 예외를 던지면 삼키지 않는다: 메시지는 큐에 남고 프로세스가 실패로 끝난다(SQS에서는 재시도·DLQ).
`--poll`: SQS 상주 폴링(worker/sqs_loop.py, AWS Worker ASG에서 실행).
SQS에서도 같은 HANDLERS를 사용하고, 성공한 메시지만 삭제한다.
"""
import json
import sys
import logging
from app.role_b_config import setting
from app.role_b_jobs import parse_job, job_mode

from common.jobs_queue import local_queue_path
from worker.jobs import ingest, recommend
from worker.jobs import b_jobs

def get_conn():
    from app.db import get_conn as connect
    return connect()


HANDLERS = {
    "ingest_postings": ingest.handle,
    "recommend_batch": recommend.handle,
    "process_document": b_jobs.process_document,
    "send_notifications": b_jobs.send_notifications,
    "fail_test": b_jobs.fail_test,
}


def dispatch(msg: dict, conn) -> None:
    handler = HANDLERS.get(msg["job_type"])
    if handler is None:
        raise ValueError(f"알 수 없는 job_type: {msg['job_type']}")
    handler(msg["payload"], conn)


def _pop_first_line() -> None:
    path = local_queue_path()
    lines = path.read_text(encoding="utf-8").splitlines()    # 처리 중 추가된 후속 메시지도 포함해서 다시 읽는다
    path.write_text("".join(l + "\n" for l in lines[1:]), encoding="utf-8")


def run_local_once() -> int:
    path = local_queue_path()
    done = 0
    conn = get_conn()
    try:
        while path.exists() and path.read_text(encoding="utf-8").strip():
            first = path.read_text(encoding="utf-8").splitlines()[0]
            dispatch(json.loads(first), conn)               # 실패 시 예외 → 메시지는 파일에 그대로 남음
            _pop_first_line()
            done += 1
    finally:
        conn.close()
    return done


def run_sqs_once(client, url) -> int:
    """공유 큐에서 작업 하나를 읽는다. 실패하면 삭제하지 않아 SQS가 재시도/DLQ 처리한다."""
    response = client.receive_message(
        QueueUrl=url, MaxNumberOfMessages=1, WaitTimeSeconds=20,
        VisibilityTimeout=300, MessageSystemAttributeNames=["ApproximateReceiveCount"])
    done = 0
    for message in response.get("Messages", []):
        conn = None
        try:
            msg = parse_job(message["Body"])
            conn = get_conn()
            dispatch(msg, conn)
            conn.commit()
            client.delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])
            done += 1
        except Exception:
            if conn is not None:
                conn.rollback()
            logging.exception("Worker job failed: message retained for retry / DLQ")
        finally:
            if conn is not None:
                conn.close()
    return done


def run_sqs(once=False):
    import boto3
    url = setting("SQS_QUEUE_URL", setting("B_SQS_QUEUE_URL"))
    if not url:
        raise RuntimeError("SQS_QUEUE_URL 설정 필요")
    client = boto3.client("sqs", region_name=setting("AWS_DEFAULT_REGION", "us-east-1"))
    while True:
        done = run_sqs_once(client, url)
        if once:
            print(f"[worker] processed={done}")
            return


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if "--poll" in sys.argv:                      # AWS Worker ASG(systemd): 재시도·DLQ 시간·SIGTERM 처리가 검증된 경로(P0-I6)
        from worker.sqs_loop import run_poll
        run_poll()
    elif job_mode() == "sqs":
        run_sqs(once="--once" in sys.argv)
    elif "--once" in sys.argv:
        print(f"[worker] processed={run_local_once()}")
    else:
        sys.exit("사용법: python -m worker.main --once | --poll")
