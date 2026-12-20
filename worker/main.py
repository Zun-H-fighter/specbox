"""Worker 진입점. `python -m worker.main --once`: 로컬 큐에 쌓인 작업을 (후속 작업 포함) 모두 처리하고 끝낸다.

핸들러가 예외를 던지면 삼키지 않는다: 메시지는 큐에 남고 프로세스가 실패로 끝난다(SQS에서는 재시도·DLQ).
`--poll`: SQS 상주 폴링(worker/sqs_loop.py, AWS Worker ASG에서 실행).
"""
import json
import sys

from app.db import get_conn
from common.jobs_queue import local_queue_path
from worker.jobs import ingest, recommend
from worker.jobs import b_jobs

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


if __name__ == "__main__":
    if "--once" in sys.argv:
        print(f"[worker] processed={run_local_once()}")
    elif "--poll" in sys.argv:
        from worker.sqs_loop import run_poll
        run_poll()
    else:
        sys.exit("사용법: python -m worker.main --once | --poll")
