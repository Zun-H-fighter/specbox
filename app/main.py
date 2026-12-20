from fastapi import FastAPI

from app.role_b import router as role_b_router   # B 담당: 서류 금고·체크리스트·알림 (/role-b/*)
from app.web import router as web_router         # 사용자 선택·프로필·추천·공고 상세
from app.web_apps import router as apps_router   # 지원 건 체크리스트 (/applications/{id})

app = FastAPI(title="specbox")
app.include_router(role_b_router)
app.include_router(web_router)
app.include_router(apps_router)


@app.get("/health")
def health():
    return {"status": "ok"}

# TODO(P0-C2~C7): 추천 목록 `/`, 공고 상세, 프로필, 헬스체크 DB 확인. B 화면(/role-b)은 이 화면들에 연결할 때까지 그대로 둔다.
