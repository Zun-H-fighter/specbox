"""지원 건 체크리스트 화면 `/applications/{id}` — P0-C5.

판정·재계산은 app/checklist.py, 조건 수정·상태 변경·재발급 알림 등 나머지 POST는 B의 /role-b/applications/* 를 그대로 쓴다.
"""
import json
from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.auth import current_user_id
from app.checklist import (EDITABLE_TYPES, QUICK_ADD, add_user_item, decode_json, match_items, normalize_exam,
                           progress, required_items, set_excluded)
from app.postings import SOURCE_NOTICE, safe_http_url
from app.recs import dday
from app.role_b import get_owned, page
from app.role_b_config import today_kst
from app.role_b_db import lock_user, transaction

router = APIRouter()
GUIDE = "제출서류는 공고문을 기준으로 확인하세요. 아래 목록은 글에서 자동으로 뽑은 후보라서, 공고문과 다르면 항목을 추가하거나 제외하세요."


def _to(app_id: int, error: str | None = None) -> RedirectResponse:
    return RedirectResponse(f"/applications/{app_id}" + (f"?error={quote(error)}" if error else ""), status_code=303)


@router.get("/applications/{app_id}")
def application_page(app_id: int, request: Request, user_id: int = Depends(current_user_id), error: str = ""):
    today = today_kst()
    with transaction() as cur:
        application = get_owned(cur, "applications", app_id, user_id)
        cur.execute("SELECT * FROM postings WHERE id=%s", (application["posting_id"],))
        posting = cur.fetchone()
        cur.execute("""SELECT c.*, d.title AS document_title FROM checklist_items c
                       LEFT JOIN documents d ON d.id = c.document_id
                       WHERE c.application_id=%s ORDER BY (c.state='excluded'), c.id""", (app_id,))
        items = cur.fetchall()
        cur.execute("SELECT * FROM notifications WHERE application_id=%s ORDER BY send_on, id", (app_id,))
        notifications = cur.fetchall()
    # 공고가 비워 둔 조건만 사용자가 자기 지원 건에 한해 고칠 수 있다(B 규칙). 자동 후보 행만 공고 항목과 짝지어 본다.
    auto = [i for i in items if i["origin"] == "auto"]
    assignments = {row["id"]: src for src, row, _ in match_items(required_items(posting["required_docs"]), auto) if row}
    for item in items:
        item["rule"] = decode_json(item["rule"], {}) or {}
        src = assignments.get(item["id"])
        item["editable"] = bool(src is not None and not src["rule"] and item["doc_type"] in EDITABLE_TYPES)
        item["exam_mins"] = {normalize_exam(o["test"]): o.get("min", "") for o in item["rule"].get("any_of", [])}
    done, total = progress(items)
    label, level = dday(posting["deadline"], today)
    counts = {}
    for item in items:
        counts[item["state"]] = counts.get(item["state"], 0) + 1
    return page(request, "application.html", application=application, p=posting, items=items, done=done, total=total,
                pct=round(done * 100 / total) if total else 0, counts=counts, notifications=notifications,
                dday=label, dday_level=level, source_link=safe_http_url(posting.get("source_url")),
                quick_add=QUICK_ADD, guide=GUIDE, error=error[:200], source_notice=SOURCE_NOTICE,
                tomorrow=today + timedelta(days=1),
                last_reminder_day=(posting["deadline"] - timedelta(days=1)) if posting["deadline"] else None)


def _mutate(app_id: int, user_id: int, action) -> RedirectResponse:
    """진행 중인 지원 건에서만 항목을 바꾼다. 입력 오류는 화면 위 안내로 돌려준다."""
    try:
        with transaction() as cur:
            lock_user(cur, user_id)
            row = get_owned(cur, "applications", app_id, user_id)
            if row["status"] != "active":
                raise HTTPException(400, "진행 중인 지원 건만 수정할 수 있습니다.")
            action(cur)
    except ValueError as e:
        return _to(app_id, str(e))
    return _to(app_id)


@router.post("/applications/{app_id}/items")
def add_item(app_id: int, doc_type: str = Form(...), label: str = Form(""), months: str = Form(""),
             user_id: int = Depends(current_user_id)):
    return _mutate(app_id, user_id, lambda cur: add_user_item(cur, app_id, doc_type, label, months))


@router.post("/applications/{app_id}/items/{item_id}/exclude")
def exclude_item(app_id: int, item_id: int, user_id: int = Depends(current_user_id)):
    return _mutate(app_id, user_id, lambda cur: set_excluded(cur, app_id, item_id, True))


@router.post("/applications/{app_id}/items/{item_id}/restore")
def restore_item(app_id: int, item_id: int, user_id: int = Depends(current_user_id)):
    return _mutate(app_id, user_id, lambda cur: set_excluded(cur, app_id, item_id, False))
