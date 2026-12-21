"""별도 프로세스로 실행하는 B 알림 스케줄러. 웹 서버 재시작과 독립적으로 한 대에서 실행."""
import logging
import time
from datetime import date, datetime

from app.role_b_config import KST
from app.role_b_jobs import enqueue, job_mode
from worker.jobs.notify import send_due


def tick(now: datetime, last_day: date | None) -> date | None:
    local = now.astimezone(KST)
    if local.hour < 9 or local.date() == last_day:
        return last_day
    if job_mode() == "sqs":
        enqueue("send_notifications", {})
    else:
        # 로컬에서는 수집 작업과 파일 큐를 두 프로세스가 동시에 소비하지 않는다.
        send_due()
    logging.info("알림 작업 실행 또는 게시 완료 %s", local.date())
    return local.date()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    last_day = None
    while True:
        try:
            last_day = tick(datetime.now(KST), last_day)
        except Exception:
            logging.exception("알림 실행 또는 게시 실패, 30초 후 재시도")
        time.sleep(30)


if __name__ == "__main__":
    main()
