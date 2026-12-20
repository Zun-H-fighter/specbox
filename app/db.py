"""DB 연결 (pymysql). 접속 정보는 .env / 환경변수 DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME.
AWS에서는 user-data가 SSM에서 읽어 환경변수로 넣는다. 값은 항상 %s 파라미터로 넘길 것.
"""
import os
from pathlib import Path

import pymysql
from dotenv import load_dotenv
from pymysql.cursors import DictCursor

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def get_conn(connect_timeout: int = 5) -> pymysql.connections.Connection:
    return pymysql.connect(
        host=os.environ["DB_HOST"], port=int(os.environ.get("DB_PORT", 3306)),
        user=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"], charset="utf8mb4", autocommit=False,
        cursorclass=DictCursor, connect_timeout=connect_timeout,
    )
