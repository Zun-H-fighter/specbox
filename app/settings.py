"""앱 설정. 값은 .env / 환경변수에서 읽는다 (CLAUDE.md 2절 모드 스위치). 비밀값은 여기 쓰지 않는다."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

STORAGE_MODE = os.environ.get("STORAGE_MODE", "local")    # local | s3
QUEUE_MODE = os.environ.get("QUEUE_MODE", "local")        # local | sqs
NOTIFY_MODE = os.environ.get("NOTIFY_MODE", "console")    # console | sns
USER_COOKIE = "specbox_user"                              # 로그인 없이 데모 사용자를 고르는 쿠키
