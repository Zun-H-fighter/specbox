"""Role B settings; existing .env and shared project configuration are untouched."""
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
KST = timezone(timedelta(hours=9))

def setting(name, default=""):
    return os.getenv(name, "").strip() or default

def today_kst():
    return datetime.now(KST).date()

def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)
