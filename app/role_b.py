"""Standalone Role B FastAPI app; also exposes router for integration by A/maintainer."""
from datetime import date, timezone, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit
import logging
import json

from fastapi import APIRouter, Depends, FastAPI, Form, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .role_b_config import setting, today_kst, KST
from .role_b_db import transaction, lock_user
from .checklist import (DOC_TYPES, CERT_TYPES, LANG_TYPES, EXAMS, GRADES, doc_exam,
                        normalize_exam, decode_json, reconcile, rebuild_active, required_items,
                        match_items, EDITABLE_TYPES, normalize_user_rule)
from .storage import save_file, delete_file, ALLOWED
from .role_b_jobs import queue_document
from worker.notify import KIND_LABEL, reschedule_reissue

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).parent / "role_b_templates"))
STATES = {"ready": "준비 완료", "missing": "미보유", "reissue_needed": "재발급 필요",
          "retest_needed": "재응시 필요"}
STATUS = {"active": "준비 중", "submitted": "제출 완료", "closed": "종료"}
log = logging.getLogger(__name__)

def safe_url(value):
    try:
        link = urlsplit(str(value or ""))
        return str(value) if link.scheme in ("http", "https") and link.hostname and not link.username else ""
    except ValueError:
        return ""

def current_user(request: Request):
    """Local single-user demo only. Real shared auth must override this dependency."""
    if setting("B_DEMO_MODE", "1") != "1":
        raise HTTPException(503, "팀 인증 연동이 필요합니다.")
    if not request.client or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "Role B 데모는 로컬에서만 사용 가능합니다.")
    host = request.url.hostname
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise HTTPException(403, "로컬 주소로 접속하세요.")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "다른 출처의 요청입니다.")
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "다른 출처의 요청입니다.")
    with transaction() as cur:
        cur.execute("SELECT id FROM users WHERE email=%s",
                    (setting("B_DEMO_USER_EMAIL", "role-b-demo@example.invalid"),))
        row = cur.fetchone()
    if not row:
        raise HTTPException(503, "먼저 python -m scripts.seed_role_b 명령을 실행하세요.")
    return row["id"]

def display_kst(value):
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST")

def page(request, name, **values):
    return templates.TemplateResponse(request=request, name=name, context={
        "types": DOC_TYPES, "states": STATES, "statuses": STATUS, "notification_kinds": KIND_LABEL,
        "safe_url": safe_url, "exam": doc_exam, "exam_types": EXAMS, "kst": display_kst,
        "cert_types": CERT_TYPES, "lang_types": LANG_TYPES,
        "queue_mode": setting("B_DOCUMENT_JOB_MODE", "local") == "sqs", **values})

def redirect(path):
    return RedirectResponse(path, status_code=303)

def fail(message, status=400):
    raise HTTPException(status, message)

def queue_after_save(user_id, doc_id):
    try:
        queue_document(user_id, doc_id)
    except Exception:
        log.exception("Document %s saved but SQS publish failed", doc_id)
        fail("서류 정보는 저장되었지만 처리 요청 전송이 실패했습니다. 금고로 돌아가 재처리 요청을 누르세요.", 502)

def get_owned(cur, table, item_id, user_id):
    if table not in {"documents", "applications"}:
        raise ValueError("invalid table")
    cur.execute(f"SELECT * FROM {table} WHERE id=%s AND user_id=%s", (item_id, user_id))
    row = cur.fetchone()
    if not row:
        fail("대상을 찾을 수 없습니다.", 404)
    return row

def validate_document(doc_type, title, issued_on, expires_on, exam_name, score_value, link_url):
    title = title.strip()
    if doc_type not in DOC_TYPES or not title or len(title) > 200:
        fail("서류 종류 및 제목을 확인하세요.")
    try:
        issued = date.fromisoformat(issued_on) if issued_on else None
        expires = date.fromisoformat(expires_on) if expires_on else None
    except ValueError:
        fail("날짜 형식이 올바르지 않습니다.")
    if issued and issued > today_kst():
        fail("발급일은 오늘 이전이어야 합니다.")
    if issued and expires and issued > expires:
        fail("만료일은 발급일보다 빠를 수 없습니다.")
    if doc_type in CERT_TYPES and not issued:
        fail("증명서 발급일을 입력하세요.")
    score = None
    if doc_type in LANG_TYPES:
        test = normalize_exam(exam_name)
        score = score_value.strip().upper()
        if test not in EXAMS[doc_type] or not score or len(score) > 20 or not expires:
            fail("어학 시험 종류, 점수, 만료일을 입력하세요.")
        if test in GRADES:
            if score not in GRADES[test] and not (test == "TOEIC_SPEAKING" and score in {"NM/NL", "NL/NM"}):
                fail("올바른 등급을 입력하세요.")
        else:
            try:
                n = Decimal(score)
                if not n.is_finite() or n < 0:
                    raise InvalidOperation
            except InvalidOperation:
                fail("숫자 점수를 입력하세요.")
        if title.startswith("[") and "]" in title:
            title = title.split("]", 1)[1].strip()
        title = f"[{test}] {title}"
        if len(title) > 200:
            fail("제목이 너무 깁니다.")
    link = link_url.strip() or None
    if link and (doc_type != "portfolio" or not safe_url(link) or len(link) > 500):
        fail("포트폴리오의 HTTP(S) 링크만 허용됩니다.")
    return doc_type, title, issued, expires, score, link

@router.get("/role-b", response_class=HTMLResponse)
def index(request: Request, user_id: int = Depends(current_user)):
    with transaction() as cur:
        cur.execute("""SELECT p.id,p.org_name AS company,p.title,p.deadline,p.source,a.id AS application_id
                       FROM postings p LEFT JOIN applications a ON a.posting_id=p.id AND a.user_id=%s
                       ORDER BY (p.source='sample') DESC,p.id DESC LIMIT 100""", (user_id,))
        postings = cur.fetchall()
        cur.execute("SELECT COUNT(*) AS count FROM documents WHERE user_id=%s", (user_id,))
        document_count = cur.fetchone()["count"]
        cur.execute("SELECT COUNT(*) AS count FROM applications WHERE user_id=%s AND status='active'", (user_id,))
        active_count = cur.fetchone()["count"]
    return page(request, "index.html", postings=postings, document_count=document_count, active_count=active_count)

@router.get("/vault", response_class=HTMLResponse)
def vault(request: Request, user_id: int = Depends(current_user)):
    with transaction() as cur:
        cur.execute("SELECT * FROM documents WHERE user_id=%s ORDER BY id DESC", (user_id,))
        docs = cur.fetchall()
    return page(request, "vault.html", docs=docs, edit=None)

@router.get("/vault/{doc_id}/edit", response_class=HTMLResponse)
def edit_document(doc_id: int, request: Request, user_id: int = Depends(current_user)):
    with transaction() as cur:
        doc = get_owned(cur, "documents", doc_id, user_id)
    return page(request, "vault.html", docs=[], edit=doc)

@router.post("/vault")
def create_document(
    doc_type: str = Form(...), title: str = Form(...), issued_on: str = Form(""),
    expires_on: str = Form(""), exam_name: str = Form(""), score_value: str = Form(""),
    link_url: str = Form(""), file: UploadFile | None = File(None),
    user_id: int = Depends(current_user),
):
    fields = validate_document(doc_type, title, issued_on, expires_on, exam_name, score_value, link_url)
    if not (file and file.filename) and not fields[-1]:
        fail("파일 또는 포트폴리오 링크를 등록하세요.")
    ext = Path(file.filename).suffix.lower() if file and file.filename else None
    if file and file.filename and ext not in ALLOWED:
        fail("지원하지 않는 파일 형식입니다.")
    key = None
    try:
        with transaction() as cur:
            lock_user(cur, user_id)
            cur.execute("""INSERT INTO documents(user_id,doc_type,title,issued_on,expires_on,score_value,link_url)
                           VALUES (%s,%s,%s,%s,%s,%s,%s)""", (user_id, *fields))
            doc_id = cur.lastrowid
            if ext:
                key = save_file(user_id, doc_id, file.file, ext)
                cur.execute("UPDATE documents SET s3_key=%s WHERE id=%s", (key, doc_id))
            rebuild_active(cur, user_id)
    except Exception as exc:
        if key:
            try:
                delete_file(key)
            except Exception:
                log.exception("Rollback file cleanup failed for %s", key)
        if isinstance(exc, ValueError):
            fail(str(exc))
        raise
    queue_after_save(user_id, doc_id)
    return redirect("/vault")

@router.post("/vault/{doc_id}/edit")
def update_document(
    doc_id: int, doc_type: str = Form(...), title: str = Form(...), issued_on: str = Form(""),
    expires_on: str = Form(""), exam_name: str = Form(""), score_value: str = Form(""),
    link_url: str = Form(""), user_id: int = Depends(current_user),
):
    fields = validate_document(doc_type, title, issued_on, expires_on, exam_name, score_value, link_url)
    with transaction() as cur:
        lock_user(cur, user_id)
        doc = get_owned(cur, "documents", doc_id, user_id)
        if not doc["s3_key"] and not fields[-1]:
            fail("파일이 없으면 포트폴리오 링크가 필요합니다.")
        cur.execute("""UPDATE documents SET doc_type=%s,title=%s,issued_on=%s,expires_on=%s,
                       score_value=%s,link_url=%s WHERE id=%s AND user_id=%s""", (*fields, doc_id, user_id))
        rebuild_active(cur, user_id)
    queue_after_save(user_id, doc_id)
    return redirect("/vault")

@router.post("/vault/{doc_id}/process")
def retry_document(doc_id: int, user_id: int = Depends(current_user)):
    if setting("B_DOCUMENT_JOB_MODE", "local") != "sqs":
        fail("재처리 요청은 SQS 모드에서 사용할 수 있습니다.")
    with transaction() as cur:
        get_owned(cur, "documents", doc_id, user_id)
    queue_after_save(user_id, doc_id)
    return redirect("/vault")

@router.post("/vault/{doc_id}/delete")
def remove_document(doc_id: int, user_id: int = Depends(current_user)):
    with transaction() as cur:
        lock_user(cur, user_id)
        doc = get_owned(cur, "documents", doc_id, user_id)
        # No dangling FK, including historic non-active applications.
        cur.execute("UPDATE checklist_items SET document_id=NULL WHERE document_id=%s", (doc_id,))
        cur.execute("DELETE FROM documents WHERE id=%s AND user_id=%s", (doc_id, user_id))
        rebuild_active(cur, user_id)
    # Storage deletion is performed after commit (no stale database pointer).
    # On failure log the orphan key for maintenance; do not silently claim success.
    try:
        delete_file(doc["s3_key"])
    except Exception:
        log.exception("Orphan original, manual cleanup required: %s", doc["s3_key"])
        fail("DB 삭제는 완료됐지만 원본 삭제가 실패했습니다. 관리자에게 문의하세요.", 502)
    return redirect("/vault")

@router.get("/role-b/postings/{posting_id}", response_class=HTMLResponse)
def posting_detail(posting_id: int, request: Request, user_id: int = Depends(current_user)):
    with transaction() as cur:
        cur.execute("SELECT *, org_name AS company, source_url AS url, qualification_raw AS requirements_text FROM postings WHERE id=%s", (posting_id,))
        posting = cur.fetchone()
        if not posting:
            fail("공고를 찾을 수 없습니다.", 404)
        cur.execute("SELECT * FROM applications WHERE posting_id=%s AND user_id=%s", (posting_id, user_id))
        application = cur.fetchone()
        items, notifications = [], []
        if application:
            cur.execute("""SELECT c.*,d.title AS document_title FROM checklist_items c
                           LEFT JOIN documents d ON d.id=c.document_id
                           WHERE c.application_id=%s ORDER BY c.id""", (application["id"],))
            items = cur.fetchall()
            assignments = {row["id"]: source for source, row, _ in
                           match_items(required_items(posting["required_docs"]), items) if row}
            for item in items:
                item["rule"] = decode_json(item["rule"], {}) or {}
                source = assignments.get(item["id"])
                item["editable"] = bool(source is not None and not source["rule"]
                                        and item["doc_type"] in EDITABLE_TYPES)
                item["exam_mins"] = {
                    normalize_exam(option["test"]): option.get("min", "")
                    for option in item["rule"].get("any_of", [])
                }
            cur.execute("SELECT * FROM notifications WHERE application_id=%s ORDER BY send_on,id",
                        (application["id"],))
            notifications = cur.fetchall()
    return page(request, "posting.html", posting=posting, application=application, items=items,
                requirements=required_items(posting["required_docs"]), notifications=notifications,
                ready=sum(item["state"] == "ready" for item in items),
                tomorrow=today_kst()+timedelta(days=1),
                last_reminder_day=(posting["deadline"]-timedelta(days=1)) if posting["deadline"] else None)

@router.post("/role-b/postings/{posting_id}/apply")
def apply(posting_id: int, user_id: int = Depends(current_user)):
    with transaction() as cur:
        lock_user(cur, user_id)
        cur.execute("SELECT id FROM postings WHERE id=%s", (posting_id,))
        if not cur.fetchone():
            fail("공고를 찾을 수 없습니다.", 404)
        cur.execute("""INSERT INTO applications(user_id,posting_id)
                       VALUES (%s,%s) ON DUPLICATE KEY UPDATE id=id""", (user_id, posting_id))
        cur.execute("SELECT id,status FROM applications WHERE user_id=%s AND posting_id=%s", (user_id, posting_id))
        application = cur.fetchone()
        if application["status"] == "active":
            reconcile(cur, application["id"])
    return redirect(f"/role-b/postings/{posting_id}")

@router.post("/role-b/applications/{app_id}/refresh")
def refresh(app_id: int, user_id: int = Depends(current_user)):
    with transaction() as cur:
        lock_user(cur, user_id)
        app_row = get_owned(cur, "applications", app_id, user_id)
        if app_row["status"] == "active":
            reconcile(cur, app_id)
    return redirect(f"/role-b/postings/{app_row['posting_id']}")

@router.post("/role-b/applications/{app_id}/status")
def update_status(app_id: int, status: str = Form(...), user_id: int = Depends(current_user)):
    if status not in STATUS:
        fail("지원 상태를 확인하세요.")
    with transaction() as cur:
        lock_user(cur, user_id)
        row = get_owned(cur, "applications", app_id, user_id)
        cur.execute("UPDATE applications SET status=%s WHERE id=%s", (status, app_id))
        if status == "active":
            reconcile(cur, app_id)
        else:
            cur.execute("DELETE FROM notifications WHERE application_id=%s AND sent_at IS NULL", (app_id,))
    return redirect(f"/role-b/postings/{row['posting_id']}")

@router.post("/role-b/applications/{app_id}/items/{item_id}")
def manual_check(app_id: int, item_id: int, state: str = Form(...), user_id: int = Depends(current_user)):
    if state not in ("ready", "missing"):
        fail("잘못된 상태입니다.")
    with transaction() as cur:
        lock_user(cur, user_id)
        row = get_owned(cur, "applications", app_id, user_id)
        if row["status"] != "active":
            fail("진행 중인 지원 건만 수정 가능합니다.")
        cur.execute("SELECT id FROM checklist_items WHERE id=%s AND application_id=%s AND doc_type='other'",
                    (item_id, app_id))
        if not cur.fetchone():
            fail("기타 항목만 수동 체크할 수 있습니다.", 404)
        cur.execute("UPDATE checklist_items SET state=%s WHERE id=%s", (state, item_id))
    return redirect(f"/role-b/postings/{row['posting_id']}")

@router.post("/role-b/applications/{app_id}/items/{item_id}/rule")
def update_item_rule(
    app_id: int, item_id: int, months: str = Form(""), rule_name: str = Form(""),
    other_text: str = Form(""), toeic_min: str = Form(""), toefl_min: str = Form(""),
    teps_min: str = Form(""), opic_min: str = Form(""), toeic_speaking_min: str = Form(""),
    user_id: int = Depends(current_user),
):
    with transaction() as cur:
        lock_user(cur, user_id)
        row = get_owned(cur, "applications", app_id, user_id)
        if row["status"] != "active":
            fail("진행 중인 지원 건만 수정할 수 있습니다.")
        # Reconcile first so stale forms cannot overwrite an official rule
        # that A has since supplied.
        reconcile(cur, app_id)
        cur.execute("SELECT required_docs FROM postings WHERE id=%s", (row["posting_id"],))
        source_items = required_items(cur.fetchone()["required_docs"])
        cur.execute("SELECT * FROM checklist_items WHERE application_id=%s ORDER BY id", (app_id,))
        matched = match_items(source_items, cur.fetchall())
        chosen = next((entry for entry in matched if entry[1] and entry[1]["id"] == item_id), None)
        if chosen is None:
            fail("체크리스트 항목이 변경되었습니다. 화면을 새로 고침하세요.", 404)
        source, existing, _ = chosen
        kind = source["doc_type"]
        if source["rule"] or kind not in EDITABLE_TYPES:
            fail("공고에 명시된 조건은 변경할 수 없습니다.", 403)
        try:
            if kind in CERT_TYPES:
                raw = {"issued_within_months": int(months)} if months.strip() else {}
            elif kind == "certificate":
                raw = {"name": rule_name} if rule_name.strip() else {}
            elif kind == "other":
                raw = {"text": other_text} if other_text.strip() else {}
            else:
                supplied = {"TOEIC": toeic_min, "TOEFL": toefl_min, "TEPS": teps_min,
                            "OPIC": opic_min, "TOEIC_SPEAKING": toeic_speaking_min}
                options = [{"test": test, "min": supplied[test]} for test in EXAMS[kind] if supplied[test].strip()]
                raw = {"any_of": options} if options else {}
            rule = normalize_user_rule(kind, raw)
        except ValueError as exc:
            fail(f"조건 입력 오류: {exc}")
        # A blank official rule permits this per-user rule, never UPDATE postings.
        cur.execute("UPDATE checklist_items SET `rule`=%s WHERE id=%s AND application_id=%s",
                    (json.dumps(rule, ensure_ascii=False), item_id, app_id))
        if kind == "other" and rule != (decode_json(existing["rule"], {}) or {}):
            cur.execute("UPDATE checklist_items SET state='missing' WHERE id=%s", (item_id,))
        reconcile(cur, app_id)
    return redirect(f"/role-b/postings/{row['posting_id']}")

@router.post("/role-b/applications/{app_id}/reissue-reminder")
def update_reissue_reminder(app_id: int, send_on: date = Form(...), user_id: int = Depends(current_user)):
    with transaction() as cur:
        lock_user(cur, user_id)
        row = get_owned(cur, "applications", app_id, user_id)
        if row["status"] != "active":
            fail("진행 중인 지원 건만 수정할 수 있습니다.")
        reconcile(cur, app_id)
        cur.execute("SELECT deadline FROM postings WHERE id=%s", (row["posting_id"],))
        row["deadline"] = cur.fetchone()["deadline"]
        try:
            reschedule_reissue(cur, row, send_on, today_kst())
        except ValueError as exc:
            fail(str(exc))
    return redirect(f"/role-b/postings/{row['posting_id']}")

@router.get("/role-b/notifications", response_class=HTMLResponse)
def notifications_page(request: Request, user_id: int = Depends(current_user)):
    with transaction() as cur:
        cur.execute("""SELECT n.*,p.org_name AS company,p.title,p.id AS posting_id FROM notifications n
                       JOIN applications a ON a.id=n.application_id
                       JOIN postings p ON p.id=a.posting_id WHERE n.user_id=%s
                       ORDER BY n.send_on,n.id""", (user_id,))
        rows = cur.fetchall()
    return page(request, "notifications.html", rows=rows)

app = FastAPI(title="SpecBox Role B (local demo)")
app.include_router(router)

@app.get("/", include_in_schema=False)
def home():
    return redirect("/role-b")

@app.get("/health")
def health():
    return {"status": "ok", "module": "role-b"}
