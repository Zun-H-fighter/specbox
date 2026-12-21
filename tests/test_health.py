from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


def test_health_db_정상():
    from app.db import get_conn
    try:
        get_conn().close()
    except Exception as e:                                   # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    r = TestClient(app).get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "db": "ok"}


def test_health_db_장애면_503이고_원인은_숨김():
    with patch("app.main.get_conn", side_effect=RuntimeError("secret-host:3306 refused")):
        r = TestClient(app).get("/health")
    assert r.status_code == 503 and r.json() == {"status": "unhealthy", "db": "down"}
    assert "secret" not in r.text


def test_health_쿼리_실패도_503():
    class Boom:
        def cursor(self):
            raise RuntimeError("lost connection")
        def close(self):
            pass
    with patch("app.main.get_conn", return_value=Boom()):
        assert TestClient(app).get("/health").status_code == 503
