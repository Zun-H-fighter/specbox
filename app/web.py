"""사용자 선택(`/users`)과 프로필(`/profile`) 화면 — P0-C2."""
import json
import logging

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from app import settings
from app.auth import LOGIN_PATH, check_same_origin, current_user_id
from app.codes import NCS, REGIONS
from app.postings import SOURCE_NOTICE, view as posting_view
from app.profile import USER_EDU, parse_profile
from app.recs import build_cards, dday, reason_chips
from app.role_b import page
from app.role_b_config import today_kst
from app.role_b_db import transaction
from common.jobs_queue import send_job

router = APIRouter()
log = logging.getLogger(__name__)
HOME = "/"


def _redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


@router.get("/")
def home(request: Request, user_id: int = Depends(current_user_id)):
    """추천 공고 목록: 점수 높은 순(같으면 마감 빠른 순). 마감 지난 공고는 뺀다."""
    today = today_kst()
    with transaction() as cur:
        cur.execute("""SELECT p.id, p.org_name, p.title, p.deadline, p.source, r.score, r.matched_keywords,
                              a.id AS application_id
                       FROM recommendations r JOIN postings p ON p.id = r.posting_id
                       LEFT JOIN applications a ON a.posting_id = p.id AND a.user_id = r.user_id
                       WHERE r.user_id = %s AND (p.deadline IS NULL OR p.deadline >= %s)
                       ORDER BY r.score DESC, p.deadline IS NULL, p.deadline, p.id DESC LIMIT 50""",
                    (user_id, today))
        cards = build_cards(cur.fetchall(), today)
        cur.execute("SELECT COUNT(*) AS n FROM postings WHERE deadline IS NULL OR deadline >= %s", (today,))
        open_postings = cur.fetchone()["n"]
    return page(request, "recs.html", cards=cards, open_postings=open_postings)


@router.get("/postings/{posting_id}")
def posting_info(posting_id: int, request: Request, user_id: int = Depends(current_user_id)):
    """공고 상세(정보만). 체크리스트는 지원 건 등록 후 B 화면에서(P0-C5에서 /applications/{id}로 옮김)."""
    today = today_kst()
    with transaction() as cur:
        cur.execute("SELECT * FROM postings WHERE id=%s", (posting_id,))
        posting = cur.fetchone()
        if not posting:
            raise HTTPException(404, "공고를 찾을 수 없습니다.")
        cur.execute("SELECT score, matched_keywords FROM recommendations WHERE user_id=%s AND posting_id=%s",
                    (user_id, posting_id))
        rec = cur.fetchone()
        cur.execute("SELECT id, status FROM applications WHERE user_id=%s AND posting_id=%s", (user_id, posting_id))
        application = cur.fetchone()
    label, level = dday(posting["deadline"], today)
    return page(request, "posting_info.html", p=posting_view(posting), dday=label, dday_level=level,
                rec=rec and {"score_pct": round(float(rec["score"]) * 100),
                             "chips": reason_chips(rec["matched_keywords"])},
                application=application, source_notice=SOURCE_NOTICE)


@router.get("/users")
def users_page(request: Request):
    with transaction() as cur:
        cur.execute("SELECT id, name, major, desired_fields FROM users ORDER BY id")
        users = cur.fetchall()
    for u in users:
        f = json.loads(u["desired_fields"]) if isinstance(u["desired_fields"], (str, bytes)) else (u["desired_fields"] or {})
        u["ncs_names"] = [NCS.get(c, c) for c in f.get("ncs", [])]
    return page(request, "users.html", users=users, current=request.cookies.get(settings.USER_COOKIE))


@router.post("/users/select")
def select_user(request: Request, user_id: int = Form(...)):
    check_same_origin(request)
    with transaction() as cur:
        cur.execute("SELECT id FROM users WHERE id=%s", (user_id,))
        if not cur.fetchone():
            raise HTTPException(404, "사용자를 찾을 수 없습니다.")
    res = _redirect(HOME)
    res.set_cookie(settings.USER_COOKIE, str(user_id), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 7)
    return res


@router.post("/users/logout")
def logout(request: Request):
    check_same_origin(request)
    res = _redirect(LOGIN_PATH)
    res.delete_cookie(settings.USER_COOKIE)
    return res


def _profile_context(user: dict, desired: dict, skills: list[str], error: str | None = None, saved: bool = False):
    return {"profile": user, "ncs_options": NCS, "region_options": REGIONS, "edu_options": USER_EDU,
            "sel_ncs": desired.get("ncs", []), "sel_regions": desired.get("regions", []),
            "sel_edu": desired.get("edu"), "skills_text": ", ".join(skills), "error": error, "saved": saved}


def _load(cur, user_id: int) -> tuple[dict, dict, list[str]]:
    cur.execute("SELECT id, name, major, desired_fields, skills FROM users WHERE id=%s", (user_id,))
    u = cur.fetchone()
    j = lambda v, d: json.loads(v) if isinstance(v, (str, bytes)) else (v if v is not None else d)  # noqa: E731
    return u, j(u["desired_fields"], {}), j(u["skills"], [])


@router.get("/profile")
def profile_page(request: Request, user_id: int = Depends(current_user_id), saved: int = 0):
    with transaction() as cur:
        u, desired, skills = _load(cur, user_id)
    return page(request, "profile.html", **_profile_context(u, desired, skills, saved=bool(saved)))


@router.post("/profile")
def profile_save(request: Request, user_id: int = Depends(current_user_id),
                 name: str = Form(""), major: str = Form(""), ncs: list[str] = Form([]),
                 regions: list[str] = Form([]), edu: str = Form(""), skills: str = Form("")):
    try:
        p = parse_profile(name, major, ncs, regions, edu, skills)
    except ValueError as e:                       # 입력 오류: 입력값을 유지한 채 폼을 다시 보여 준다
        with transaction() as cur:
            u, _, _ = _load(cur, user_id)
        u = {**u, "name": name, "major": major}
        ctx = _profile_context(u, {"ncs": ncs, "regions": regions, "edu": edu}, [skills], error=str(e))
        ctx["skills_text"] = skills
        res = page(request, "profile.html", **ctx)
        res.status_code = 400
        return res
    with transaction() as cur:
        cur.execute("UPDATE users SET name=%s, major=%s, desired_fields=%s, skills=%s WHERE id=%s",
                    (p["name"], p["major"], json.dumps(p["desired_fields"]),
                     json.dumps(p["skills"], ensure_ascii=False), user_id))
    # 저장 후(커밋 뒤) 추천 재계산 요청. 발행 실패는 저장을 되돌리지 않고 로그만 남긴다(다음 배치가 다시 계산).
    try:
        send_job("recommend_batch", {"user_ids": [user_id]})
        if settings.QUEUE_MODE == "local":        # 로컬에는 상시 Worker가 없으니 같은 프로세스에서 바로 처리
            from worker.main import run_local_once
            run_local_once()
    except Exception:                             # noqa: BLE001
        log.exception("recommend_batch 발행/처리 실패 (user_id=%s)", user_id)
    return _redirect("/profile?saved=1")
