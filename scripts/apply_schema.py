"""db/schema.sql을 DB에 적용한다. 테이블이 이미 있으면 건너뛴다(다시 실행해도 안전).
RDS는 비공개라 Web·Worker 인스턴스에서 실행: `python -m scripts.apply_schema` (DB_* 환경변수 필요)."""
import re
from pathlib import Path

from app.db import get_conn

SCHEMA = Path(__file__).resolve().parent.parent / "db" / "schema.sql"
EXPECTED = ["users", "postings", "recommendations", "documents", "applications", "checklist_items", "notifications"]


def split_statements(sql: str) -> list[str]:
    """`--` 주석을 지우고 `;`로 나눈다(스키마에 문자열 안의 세미콜론이 없다는 전제 — 테스트가 검사)."""
    no_comments = re.sub(r"--[^\n]*", "", sql)
    return [s.strip() for s in no_comments.split(";") if s.strip()]


def main() -> None:
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT table_name AS t FROM information_schema.tables WHERE table_schema = DATABASE()")
            have = {r["t"] for r in cur.fetchall()}
            todo = [s for s in split_statements(SCHEMA.read_text(encoding="utf-8"))
                    if (m := re.match(r"CREATE TABLE\s+`?(\w+)`?", s, re.I)) and m.group(1) not in have]
            for s in todo:
                cur.execute(s)
        conn.commit()
    finally:
        conn.close()
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT table_name AS t FROM information_schema.tables WHERE table_schema = DATABASE()")
            now = {r["t"] for r in cur.fetchall()}
    finally:
        conn.close()
    missing = [t for t in EXPECTED if t not in now]
    print(f"[schema] 새로 만든 테이블 {len(todo)}개, 전체 {len(now)}개" + (f", 없음: {missing}" if missing else ""))
    if missing:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
