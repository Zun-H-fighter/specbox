from contextlib import contextmanager
from .role_b_config import setting

@contextmanager
def transaction():
    """One connection per request/job, commit on success, rollback on failure."""
    import pymysql
    tls = {}
    if setting("B_DB_SSL_CA"):
        tls = {"ssl_ca": setting("B_DB_SSL_CA"), "ssl_verify_cert": True, "ssl_verify_identity": True}
    connection = pymysql.connect(
        host=setting("DB_HOST", "127.0.0.1"),
        port=int(setting("DB_PORT", "3306")),
        user=setting("DB_USER", "specbox"),
        password=setting("DB_PASSWORD", "specbox-local"),
        database=setting("DB_NAME", "specbox"),
        charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
        autocommit=False, init_command="SET time_zone = '+00:00'",
        connect_timeout=5, **tls,
    )
    try:
        with connection.cursor() as cur:
            yield cur
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()

def lock_user(cur, user_id):
    cur.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (user_id,))
    if not cur.fetchone():
        raise ValueError("사용자가 존재하지 않습니다.")
