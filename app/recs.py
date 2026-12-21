"""추천 목록 화면용 변환 (DB 없는 순수 함수). matched_keywords 형식은 docs/SPEC.md 3-1절."""
import json
from datetime import date

from app.codes import NCS, REGIONS


def dday(deadline: date | None, today: date) -> tuple[str, str]:
    """(라벨, 강조 단계). 단계: soon(3일 이내) / normal / none."""
    if deadline is None:
        return "마감일 미정", "none"
    n = (deadline - today).days
    if n < 0:
        return "마감", "none"
    return ("D-day" if n == 0 else f"D-{n}"), ("soon" if n <= 3 else "normal")


def reason_chips(matched) -> list[dict]:
    """근거 객체 → 화면 칩 [{"text","kind"}]. kind: keyword(내 스킬과 일치) / reason(조건 일치) / warn(감점)."""
    if isinstance(matched, (str, bytes)):
        matched = json.loads(matched)
    if isinstance(matched, list):                      # 예전 형식(키워드 배열)도 받는다
        matched = {"keywords": matched}
    m = matched or {}
    chips = [{"text": k, "kind": "keyword"} for k in m.get("keywords", [])]
    chips += [{"text": f"희망 직무 · {NCS.get(c, c)}", "kind": "reason"} for c in m.get("ncs", [])]
    chips += [{"text": f"지역 · {REGIONS.get(c, c)}", "kind": "reason"} for c in m.get("regions", [])]
    if m.get("edu_ok"):
        chips.append({"text": "학력 충족", "kind": "reason"})
    if m.get("penalized"):
        chips.append({"text": "제목에 희망 분야 단서 없음", "kind": "warn"})
    return chips


def build_cards(rows: list[dict], today: date) -> list[dict]:
    cards = []
    for r in rows:
        label, level = dday(r["deadline"], today)
        cards.append({**r, "dday": label, "dday_level": level,
                      "score_pct": round(float(r["score"]) * 100),
                      "chips": reason_chips(r["matched_keywords"])})
    return cards
