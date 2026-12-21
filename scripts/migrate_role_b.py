"""P1-B5 추가 컬럼을 기존 DB에 안전하게 적용한다. 로컬 또는 팀 DB 관리자만 실행."""
from pathlib import Path
from app.role_b_db import transaction


def migrate() -> bool:
    with transaction() as cur:
        cur.execute("""SELECT 1 FROM information_schema.COLUMNS
                       WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='documents'
                             AND COLUMN_NAME='processing_metadata'""")
        if cur.fetchone():
            return False
        path = Path(__file__).resolve().parents[1] / "db/migrations/role_b_processing_metadata.sql"
        # 파일에 정의된 고정 SQL만 실행한다; 사용자 입력은 받지 않는다.
        statement = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                              if not line.lstrip().startswith("--"))
        cur.execute(statement)
    return True


if __name__ == "__main__":
    print("processing_metadata 컬럼 추가 완료" if migrate() else "processing_metadata 컬럼이 이미 있습니다.")
