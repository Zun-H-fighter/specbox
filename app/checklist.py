"""Role B-1 ~ B-7. Pure judgement and database reconciliation."""
from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
import re

CERT_TYPES = {"graduation", "graduation_expected", "enrollment", "transcript"}
LANG_TYPES = {"english_score", "english_speaking"}
DOC_TYPES = {
    "resume": "이력서", "enrollment": "재학증명서", "graduation": "졸업증명서",
    "graduation_expected": "졸업예정증명서", "transcript": "성적증명서",
    "english_score": "어학 성적", "english_speaking": "어학 말하기",
    "certificate": "자격증", "portfolio": "포트폴리오", "other": "기타",
}
GRADES = {
    "OPIC": "NL NM NH IL IM1 IM2 IM3 IH AL".split(),
    "TOEIC_SPEAKING": "NL NM NH IL IM1 IM2 IM3 IH AL AM AH".split(),
}
# The shared schema has no exam-name column. Store a canonical prefix in title.
EXAMS = {"english_score": ["TOEIC", "TOEFL", "TEPS"],
         "english_speaking": ["OPIC", "TOEIC_SPEAKING"]}
ALIASES = {"토익": "TOEIC", "토플": "TOEFL", "텝스": "TEPS", "오픽": "OPIC",
           "토익스피킹": "TOEIC_SPEAKING", "토스": "TOEIC_SPEAKING"}

def normalize_exam(value):
    value = str(value or "").upper().strip().replace("-", "_").replace(" ", "_")
    return ALIASES.get(value, value)

def doc_exam(doc):
    title = str(doc.get("title") or "")
    prefix = re.match(r"^\[([^\]]+)\]", title)
    if prefix:
        return normalize_exam(prefix.group(1))
    # Older manually inserted rows: check specific aliases before TOEIC.
    normalized = title.upper().replace(" ", "").replace("_", "")
    for alias in ("TOEICSPEAKING", "토익스피킹", "토스", "OPIC", "오픽", "TOEFL", "토플", "TEPS", "텝스", "TOEIC", "토익"):
        if alias in normalized:
            return "TOEIC_SPEAKING" if alias == "TOEICSPEAKING" else normalize_exam(alias)
    return ""

def as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None

def months_before(base: date, months: int) -> date:
    if months < 0:
        raise ValueError("months must be nonnegative")
    year, month = divmod(base.year * 12 + base.month - 1 - months, 12)
    month += 1
    return date(year, month, min(base.day, monthrange(year, month)[1]))

def _recent(docs, expiry=False):
    key = "expires_on" if expiry else "issued_on"
    return max(docs, key=lambda d: (as_date(d.get(key)) or date.min,
                 as_date(d.get("issued_on")) or date.min, d["id"]))

def _name(text):
    text = re.sub(r"\s+", "", str(text or "")).casefold()
    return re.sub(r"(자격증)?사본$|자격증$", "", text)

def _score_ok(exam, score, minimum):
    if score is None or not str(score).strip():
        return False
    if exam in GRADES:
        grades = GRADES[exam]
        a, b = str(score).upper().strip(), str(minimum or "").upper().strip()
        # YBM publishes the two bottom Speaking levels as a combined band.
        if exam == "TOEIC_SPEAKING":
            a = "NM" if a in {"NL", "NM", "NM/NL", "NL/NM"} else a
            b = "NM" if b in {"NL", "NM", "NM/NL", "NL/NM"} else b
        return a in grades and (minimum is None or (b in grades and grades.index(a) >= grades.index(b)))
    try:
        actual = Decimal(str(score))
        target = Decimal(str(minimum)) if minimum is not None else Decimal(0)
        return actual.is_finite() and target.is_finite() and actual >= target and actual >= 0
    except InvalidOperation:
        return False

def judge_item(item: dict, docs: list[dict], base: date) -> tuple[str, int | None]:
    kind = item["doc_type"]
    rule = item.get("rule") or {}
    if item.get("state") == "excluded":
        return "excluded", None
    if kind == "other" or kind not in DOC_TYPES:
        return "missing", None
    matching = [d for d in docs if d.get("doc_type") == kind]
    if kind == "certificate" and ("any_of_names" in rule or "name" in rule):
        # 두 형식 모두 공고의 자격증 전체 이름이 서류명에 포함되어야 한다.
        candidates = rule.get("any_of_names") or [rule.get("name")]
        if not isinstance(candidates, list):
            candidates = []
        names = [_name(n) for n in candidates if isinstance(n, str) and _name(n)]
        matching = [d for d in matching if any(n in _name(d.get("title")) for n in names)]
    if not matching:
        return "missing", None
    if kind in CERT_TYPES and rule.get("issued_within_months") is not None:
        cutoff = months_before(base, int(rule["issued_within_months"]))
        valid = [d for d in matching if (issued := as_date(d.get("issued_on"))) and cutoff <= issued <= base]
        return ("ready", _recent(valid)["id"]) if valid else ("reissue_needed", _recent(matching)["id"])
    if kind in LANG_TYPES:
        options = rule.get("any_of") or []
        relevant, valid = [], []
        for d in matching:
            exam = doc_exam(d)
            choices = [o for o in options if normalize_exam(o.get("test")) == exam] if options else [{"min": None}]
            if not choices:
                continue
            relevant.append(d)
            expiry = as_date(d.get("expires_on"))
            issued = as_date(d.get("issued_on"))
            # Unknown expiry is not silently treated as proof of validity.
            if expiry and expiry >= base and (not issued or issued <= base) and exam in EXAMS[kind] and any(
                _score_ok(exam, d.get("score_value"), o.get("min")) for o in choices
            ):
                valid.append(d)
        if valid:
            return "ready", _recent(valid, True)["id"]
        if relevant:
            return "retest_needed", _recent(relevant, True)["id"]
        return "missing", None
    return "ready", _recent(matching)["id"]

def decode_json(value, default):
    if value is None:
        return default
    return json.loads(value) if isinstance(value, (str, bytes, bytearray)) else value

def required_items(raw):
    result = []
    for item in decode_json(raw, []):
        kind = item.get("doc_type")
        rule = item.get("rule") or {}
        if kind not in DOC_TYPES:
            kind, rule = "other", {"text": str(item.get("doc_type") or "미확인 서류")}
        result.append({"doc_type": kind, "rule": rule, "label": item.get("label"),
                       "optional": bool(item.get("optional")), "evidence": item.get("evidence")})
    return result

EDITABLE_TYPES = CERT_TYPES | LANG_TYPES | {"certificate", "other"}

def check_demo_text(*values: str) -> None:
    """B 입력란에서 주민등록번호 형태의 문자열을 거부하고 값은 기록하지 않는다."""
    for value in values:
        if re.search(r"(?<!\d)\d{6}[\s-]*[0-9]\d{6}(?!\d)", str(value or "")):
            raise ValueError("주민등록번호는 입력할 수 없습니다. 가상 서류만 사용하세요.")


def normalize_user_rule(kind, rule):
    """Validate user-only rules; retain the team's exact JSON field names."""
    if kind not in EDITABLE_TYPES or not isinstance(rule, dict):
        raise ValueError("수정할 수 없는 서류 조건입니다.")
    if not rule:
        return {}
    if kind in CERT_TYPES:
        n = rule.get("issued_within_months")
        if set(rule) != {"issued_within_months"} or type(n) is not int or not 1 <= n <= 120:
            raise ValueError("발급 기준은 1~120개월의 정수입니다.")
        return {"issued_within_months": n}
    if kind in {"certificate", "other"}:
        field = "name" if kind == "certificate" else "text"
        val = rule.get(field)
        if set(rule) != {field} or not isinstance(val, str) or not 1 <= len(val.strip()) <= 200:
            raise ValueError("1~200자의 조건을 입력하세요.")
        check_demo_text(val)
        return {field: val.strip()}
    if set(rule) != {"any_of"} or not isinstance(rule["any_of"], list) or not 1 <= len(rule["any_of"]) <= len(EXAMS[kind]):
        raise ValueError("시험 종류와 최소 점수를 선택하세요.")
    result, seen = [], set()
    for option in rule["any_of"]:
        if not isinstance(option, dict) or set(option) != {"test", "min"}:
            raise ValueError("시험 조건은 test와 min으로 구성해야 합니다.")
        test = normalize_exam(option["test"])
        if test not in EXAMS[kind] or test in seen:
            raise ValueError("지원하지 않는 시험이거나 시험이 중복되었습니다.")
        seen.add(test)
        value = option["min"]
        if test in GRADES:
            value = str(value).strip().upper()
            if value not in GRADES[test] and not (test == "TOEIC_SPEAKING" and value in {"NL/NM", "NM/NL"}):
                raise ValueError("유효한 최소 등급을 입력하세요.")
        else:
            try:
                n = Decimal(str(value))
                # Course prototype uses whole-number exam scores.
                if not n.is_finite() or n < 0 or n != n.to_integral_value() or n > 100000:
                    raise InvalidOperation
                value = int(n)
            except (InvalidOperation, ValueError):
                raise ValueError("최소 점수는 0 이상의 정수여야 합니다.") from None
        result.append({"test": "OPIc" if test == "OPIC" else test, "min": value})
    return {"any_of": result}

def _key(kind, rule):
    return kind, json.dumps(decode_json(rule, {}) or {}, sort_keys=True, ensure_ascii=False)

def match_items(requirements, old):
    """Return (source item, existing row, effective rule).
    
    Exact source rules take priority. An unmatched existing row of the same
    type can retain a user override only when the posting supplies an empty
    rule. Existing row IDs are stable and duplicate types are matched in order.
    """
    matches = [None] * len(requirements)
    used = set()
    # Nonempty official rules have priority over user-entered conditions.
    for i in sorted(range(len(requirements)), key=lambda i: not bool(requirements[i]["rule"])):
        item = requirements[i]
        k = _key(item["doc_type"], item["rule"])
        for row in old:
            if row["id"] not in used and _key(row["doc_type"], row["rule"]) == k:
                matches[i] = row
                used.add(row["id"])
                break
    for i, item in enumerate(requirements):
        if matches[i] is None and not item["rule"] and item["doc_type"] in EDITABLE_TYPES:
            for row in old:
                if row["id"] in used or row["doc_type"] != item["doc_type"]:
                    continue
                rule = decode_json(row["rule"], {}) or {}
                try:
                    normalize_user_rule(item["doc_type"], rule)
                except ValueError:
                    continue
                matches[i] = row
                used.add(row["id"])
                break
    result = []
    for item, row in zip(requirements, matches):
        rule = item["rule"]
        if not rule and row and item["doc_type"] in EDITABLE_TYPES:
            # Source has no requirement; the checklist row is the user's own.
            rule = decode_json(row["rule"], {}) or {}
        result.append((item, row, rule))
    return result

def reconcile(cur, application_id, base=None):
    """Caller holds user row lock. Preserves eligible user rules and row IDs."""
    from .role_b_config import today_kst
    from worker.notify import synchronize_notifications
    cur.execute("""SELECT a.*, p.required_docs, p.deadline FROM applications a
                   JOIN postings p ON p.id=a.posting_id WHERE a.id=%s FOR UPDATE""",
                (application_id,))
    app = cur.fetchone()
    if not app:
        raise ValueError("지원 건이 존재하지 않습니다.")
    cur.execute("SELECT * FROM documents WHERE user_id=%s", (app["user_id"],))
    docs = cur.fetchall()
    cur.execute("SELECT * FROM checklist_items WHERE application_id=%s ORDER BY id", (application_id,))
    old_all = cur.fetchall()
    old = [r for r in old_all if r.get("origin", "auto") == "auto"]      # 공고 자동 후보에서 온 행
    user_rows = [r for r in old_all if r.get("origin") == "user"]        # 사용자가 직접 추가한 행(공고가 바뀌어도 지우지 않는다)
    states, used = [], set()
    today = base or today_kst()
    deadline = as_date(app["deadline"]) or today
    for item, existing, rule in match_items(required_items(app["required_docs"]), old):
        kind = item["doc_type"]
        label = item.get("label") or DOC_TYPES[kind]
        if existing and existing["state"] == "excluded":                 # 사용자가 제외한 항목은 재계산해도 제외 유지
            used.add(existing["id"])
            cur.execute("UPDATE checklist_items SET label=%s, optional=%s, evidence=%s WHERE id=%s",
                        (label, item.get("optional", False), item.get("evidence"), existing["id"]))
            continue
        state, doc_id = judge_item({"doc_type": kind, "rule": rule}, docs, deadline)
        if kind == "other" and existing and existing["state"] == "ready":
            state = "ready"
        states.append(state)
        if existing:
            used.add(existing["id"])
            # 수집 때마다 required_docs가 덮어써지므로 표시용 label/optional/evidence도 같이 맞춘다
            cur.execute("""UPDATE checklist_items SET state=%s, document_id=%s, label=%s, optional=%s, evidence=%s
                           WHERE id=%s""",
                        (state, doc_id, label, item.get("optional", False), item.get("evidence"), existing["id"]))
        else:
            cur.execute("""INSERT INTO checklist_items(application_id,doc_type,label,`rule`,origin,optional,evidence,document_id,state)
                           VALUES (%s,%s,%s,%s,'auto',%s,%s,%s,%s)""",
                        (application_id, kind, label, json.dumps(rule, ensure_ascii=False),
                         item.get("optional", False), item.get("evidence"), doc_id, state))
    for row in old:
        if row["id"] not in used:
            cur.execute("DELETE FROM checklist_items WHERE id=%s", (row["id"],))
    for row in user_rows:
        if row["state"] == "excluded":
            continue
        state, doc_id = judge_item({"doc_type": row["doc_type"], "rule": decode_json(row["rule"], {}) or {}},
                                   docs, deadline)
        if row["doc_type"] == "other" and row["state"] == "ready":
            state = "ready"
        states.append(state)
        cur.execute("UPDATE checklist_items SET state=%s, document_id=%s WHERE id=%s", (state, doc_id, row["id"]))
    synchronize_notifications(cur, app, states, today, [row["state"] for row in old_all])

def rebuild_active(cur, user_id):
    cur.execute("SELECT id FROM applications WHERE user_id=%s AND status='active' ORDER BY id",
                (user_id,))
    for row in cur.fetchall():
        reconcile(cur, row["id"])

def build_checklist(application_id: int) -> None:
    from .role_b_db import transaction, lock_user
    with transaction() as cur:
        cur.execute("SELECT user_id FROM applications WHERE id=%s", (application_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("지원 건이 존재하지 않습니다.")
        lock_user(cur, row["user_id"])
        reconcile(cur, application_id)


# ---------------------------------------------------------------- 진행률·항목 추가·제외 (SPEC P0-B1)

def progress(items: list[dict]) -> tuple[int, int]:
    """(준비된 수, 분모). 분모에서 제외(excluded)와 해당자만(optional) 항목은 뺀다. 분자도 같은 항목만 센다."""
    counted = [i for i in items if i["state"] != "excluded" and not i.get("optional")]
    return sum(i["state"] == "ready" for i in counted), len(counted)

# 빠른 추가 버튼에 들어가는 서류 (ROLE_B.md 10절)
QUICK_ADD = {
    "graduation_expected": "졸업(예정)증명서", "graduation": "졸업증명서", "transcript": "성적증명서",
    "english_score": "어학 성적표", "english_speaking": "어학 말하기 성적표",
    "certificate": "자격증 사본", "other": "경력증명서·기타 서류",
}

def build_user_item(doc_type: str, label: str = "", months=None) -> tuple[str, str, dict]:
    """사용자 추가 입력 → (doc_type, label, rule). 잘못된 값은 ValueError (DB 없는 순수 함수).

    자격증은 label을 자격증 이름으로 보고 rule.any_of_names=[이름], 기타는 rule.text=label,
    증명서류는 months가 있으면 issued_within_months. 어학은 조건 없이 '해당 시험 성적이 유효하면 준비됨'."""
    if doc_type not in QUICK_ADD:
        raise ValueError("추가할 수 없는 서류 종류입니다.")
    label = " ".join((label or "").split())
    check_demo_text(label)
    if len(label) > 200:
        raise ValueError("이름은 200자 이하로 입력하세요.")
    if doc_type in ("certificate", "other") and not label:
        raise ValueError("자격증 이름 또는 서류 이름을 입력하세요.")
    rule: dict = {}
    if doc_type == "certificate":
        rule = {"any_of_names": [label]}
    elif doc_type == "other":
        rule = {"text": label}
    elif doc_type in CERT_TYPES and str(months or "").strip():
        try:
            n = int(str(months).strip())
        except ValueError:
            raise ValueError("발급 기준은 1~120개월의 정수입니다.") from None
        if not 1 <= n <= 120:
            raise ValueError("발급 기준은 1~120개월의 정수입니다.")
        rule = {"issued_within_months": n}
    return doc_type, label or QUICK_ADD[doc_type], rule

def add_user_item(cur, application_id, doc_type, label="", months=None):
    """사용자 항목 추가(origin='user') 후 재계산. 호출자가 사용자 행 잠금을 잡고 있어야 한다."""
    kind, label, rule = build_user_item(doc_type, label, months)
    cur.execute("SELECT id FROM checklist_items WHERE application_id=%s AND doc_type=%s AND label=%s",
                (application_id, kind, label))
    if cur.fetchone():
        raise ValueError("이미 같은 항목이 있습니다.")
    cur.execute("""INSERT INTO checklist_items(application_id,doc_type,label,`rule`,origin,optional,evidence,state)
                   VALUES (%s,%s,%s,%s,'user',0,NULL,'missing')""",
                (application_id, kind, label, json.dumps(rule, ensure_ascii=False)))
    reconcile(cur, application_id)

def set_excluded(cur, application_id, item_id, excluded: bool):
    """항목 제외/다시 포함. 행은 지우지 않고 state만 바꾼다(재계산해도 제외 유지). 호출자가 사용자 행 잠금을 잡는다."""
    cur.execute("SELECT id FROM checklist_items WHERE id=%s AND application_id=%s", (item_id, application_id))
    if not cur.fetchone():
        raise ValueError("체크리스트 항목을 찾을 수 없습니다.")
    if excluded:
        cur.execute("UPDATE checklist_items SET state='excluded', document_id=NULL WHERE id=%s", (item_id,))
    else:
        cur.execute("UPDATE checklist_items SET state='missing' WHERE id=%s", (item_id,))   # 곧 재계산
    reconcile(cur, application_id)


def exclude_item(cur, application_id: int, item_id: int) -> None:
    """SPEC B1 이름으로도 기존 제외 동작을 제공한다. 호출자가 소유권과 잠금을 확인한다."""
    set_excluded(cur, application_id, item_id, True)
