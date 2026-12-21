"""데모 사용자 선택(쿠키). 로그인·비밀번호 없음 — SPEC 3-1 결정(비밀번호 컬럼 없음).

쿠키 값은 users.id 그대로라 누구나 다른 데모 사용자로 바꿀 수 있다. 데모용 가짜 데이터만 있다는 전제이며,
실제 개인정보를 받는 서비스에는 쓸 수 없는 방식이다(보고서에 한계로 명시).
"""
from fastapi import HTTPException, Request

from app.role_b_db import transaction
from app.settings import USER_COOKIE

LOGIN_PATH = "/users"


def _need_user() -> HTTPException:
    return HTTPException(303, "사용자를 선택하세요.", headers={"Location": LOGIN_PATH})


def check_same_origin(request: Request) -> None:
    """상태를 바꾸는 요청(POST 등)은 같은 출처에서 온 것만 받는다(쿠키 인증이라 CSRF 방어 필요)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "다른 출처의 요청입니다.")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "다른 출처의 요청입니다.")


def user_row(request: Request) -> dict | None:
    """쿠키의 사용자 행(id, name). 쿠키가 없거나 없는 사용자면 None."""
    raw = request.cookies.get(USER_COOKIE, "")
    if not raw.isdigit():
        return None
    with transaction() as cur:
        cur.execute("SELECT id, name FROM users WHERE id=%s", (int(raw),))
        return cur.fetchone()


def current_user_id(request: Request) -> int:
    check_same_origin(request)
    row = user_row(request)
    if not row:
        raise _need_user()
    return row["id"]
