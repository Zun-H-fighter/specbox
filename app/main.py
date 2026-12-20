import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.db import get_conn

from app.role_b import router as role_b_router   # B 담당: 서류 금고·체크리스트·알림 (/role-b/*)
from app.web import router as web_router         # 사용자 선택·프로필·추천·공고 상세
from app.web_apps import router as apps_router   # 지원 건 체크리스트 (/applications/{id})

log = logging.getLogger(__name__)
app = FastAPI(title="specbox")
app.include_router(role_b_router)
app.include_router(web_router)
app.include_router(apps_router)


@app.get("/health")
def health():
    """ALB 헬스체크용. DB에 SELECT 1이 되어야 정상(200), 안 되면 503 — 대상 그룹이 이 인스턴스를 빼도록."""
    try:
        conn = get_conn(connect_timeout=2)        # 헬스체크 제한 시간 안에 끝나도록 짧게
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                cur.fetchone()
        finally:
            conn.close()
    except Exception:                             # noqa: BLE001  원인 문구는 응답에 싣지 않는다(내부 정보)
        log.exception("health: DB 확인 실패")
        return JSONResponse({"status": "unhealthy", "db": "down"}, status_code=503)
    return {"status": "ok", "db": "ok"}
