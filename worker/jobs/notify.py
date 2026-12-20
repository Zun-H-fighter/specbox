"""SPEC P0-B4 예약/발송 인터페이스 — 기존 B 트랜잭션과 알림 정책을 그대로 사용."""
from app.checklist import build_checklist
from worker.notify import dispatch_due


def schedule_for_application(application_id: int) -> None:
    build_checklist(application_id)


def send_due(force: bool = False, application_id: int | None = None) -> int:
    return dispatch_due(force=force, application_id=application_id)
