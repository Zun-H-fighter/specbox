import json
import uuid
from datetime import timedelta

import pytest

from app.checklist import add_user_item, build_user_item, judge_item, progress, reconcile, set_excluded
from app.role_b_config import today_kst


def _i(state, optional=False):
    return {"state": state, "optional": optional}


def test_progress_제외와_해당자만은_분모에서_뺀다():
    items = [_i("ready"), _i("missing"), _i("reissue_needed"), _i("excluded"), _i("missing", True), _i("ready", True)]
    assert progress(items) == (1, 3)          # 필수 3개 중 1개. optional ready는 분자에 안 센다
    assert progress([]) == (0, 0)
    assert progress([_i("excluded")]) == (0, 0)


def test_judge_item_제외는_그대로():
    assert judge_item({"doc_type": "resume", "rule": {}, "state": "excluded"}, [{"doc_type": "resume", "id": 1}],
                      today_kst()) == ("excluded", None)


def test_자격증_any_of_names_부분일치():
    from datetime import date
    docs = [{"id": 1, "doc_type": "certificate", "title": "컴퓨터활용능력 1급"}]
    rule = {"any_of_names": ["정보처리기사", "빅데이터분석기사"]}
    assert judge_item({"doc_type": "certificate", "rule": rule}, docs, date(2026, 12, 1)) == ("missing", None)
    docs.append({"id": 2, "doc_type": "certificate", "title": "정보처리기사 (2025)"})
    assert judge_item({"doc_type": "certificate", "rule": rule}, docs, date(2026, 12, 1)) == ("ready", 2)


def test_build_user_item():
    assert build_user_item("certificate", " 정보처리  기사 ") == ("certificate", "정보처리 기사", {"any_of_names": ["정보처리 기사"]})
    assert build_user_item("other", "경력증명서") == ("other", "경력증명서", {"text": "경력증명서"})
    assert build_user_item("graduation_expected", "", "3") == ("graduation_expected", "졸업(예정)증명서", {"issued_within_months": 3})
    assert build_user_item("english_speaking") == ("english_speaking", "어학 말하기 성적표", {})
    assert build_user_item("transcript", "", "")[2] == {}


@pytest.mark.parametrize("args", [("resume", "x"), ("certificate", ""), ("other", "  "), ("graduation", "", "0"),
                                  ("graduation", "", "abc"), ("graduation", "", "121"), ("other", "x" * 201)])
def test_build_user_item_거부(args):
    with pytest.raises(ValueError):
        build_user_item(*args)


# ---- 실제 DB: 제외·사용자 항목·알림 연동
@pytest.fixture
def scenario():
    from app.role_b_db import transaction
    try:
        with transaction() as cur:
            cur.execute("SELECT 1")
    except Exception as e:                                   # noqa: BLE001
        pytest.skip(f"DB 접속 불가: {type(e).__name__}")
    today = today_kst()
    required = [
        {"doc_type": "graduation_expected", "label": "졸업(예정)증명서", "rule": {"issued_within_months": 3}, "optional": False, "evidence": "근거1"},
        {"doc_type": "certificate", "label": "국가기술자격증 사본 (택1)", "rule": {"any_of_names": ["정보처리기사", "AICE"]}, "optional": False, "evidence": "근거2"},
        {"doc_type": "other", "label": "취업지원대상자 증명서 (해당자)", "rule": {"text": "취업지원대상자 증명서"}, "optional": True, "evidence": "근거3"},
    ]
    ids = {}
    with transaction() as cur:
        cur.execute("INSERT INTO users (email, name, desired_fields, skills) VALUES (%s,'C5테스트','{}','[]')",
                    [f"c5{uuid.uuid4().hex[:8]}@test.local"])
        ids["uid"] = uid = cur.lastrowid
        cur.execute("""INSERT INTO postings (source, source_id, org_name, title, deadline, required_docs, raw_json)
                       VALUES ('sample', %s, '테스트기관', 'C5 테스트 공고', %s, %s, '{}')""",
                    [900000000 + uuid_int() % 99999999, today + timedelta(days=10), json.dumps(required, ensure_ascii=False)])
        ids["pid"] = cur.lastrowid
        cur.execute("INSERT INTO documents (user_id, doc_type, title, issued_on) VALUES (%s,'graduation_expected','졸업예정증명서',%s)",
                    [uid, today - timedelta(days=150)])
        cur.execute("INSERT INTO documents (user_id, doc_type, title, issued_on) VALUES (%s,'certificate','정보처리기사',%s)",
                    [uid, today - timedelta(days=400)])
        cur.execute("INSERT INTO applications (user_id, posting_id) VALUES (%s,%s)", [uid, ids["pid"]])
        ids["aid"] = cur.lastrowid
    yield ids
    with transaction() as cur:
        cur.execute("DELETE FROM notifications WHERE user_id=%s", [ids["uid"]])
        cur.execute("DELETE FROM checklist_items WHERE application_id=%s", [ids["aid"]])
        cur.execute("DELETE FROM applications WHERE id=%s", [ids["aid"]])
        cur.execute("DELETE FROM documents WHERE user_id=%s", [ids["uid"]])
        cur.execute("DELETE FROM users WHERE id=%s", [ids["uid"]])
        cur.execute("DELETE FROM postings WHERE id=%s", [ids["pid"]])


def uuid_int():
    return uuid.uuid4().int


def _items(cur, aid):
    cur.execute("SELECT * FROM checklist_items WHERE application_id=%s ORDER BY id", [aid])
    return cur.fetchall()


def _kinds(cur, aid):
    cur.execute("SELECT kind FROM notifications WHERE application_id=%s AND sent_at IS NULL", [aid])
    return {r["kind"] for r in cur.fetchall()}


def test_제외_추가_복원_알림(scenario):
    from app.role_b_db import lock_user, transaction
    aid, uid = scenario["aid"], scenario["uid"]
    with transaction() as cur:
        lock_user(cur, uid)
        reconcile(cur, aid)
        items = {r["doc_type"]: r for r in _items(cur, aid)}
        assert items["graduation_expected"]["state"] == "reissue_needed"
        assert items["certificate"]["state"] == "ready" and items["other"]["state"] == "missing"
        assert items["other"]["optional"] and items["other"]["label"].startswith("취업지원대상자") and items["other"]["evidence"] == "근거3"
        assert progress(list(items.values())) == (1, 2)
        assert "reissue_reminder" in _kinds(cur, aid)

        # 제외: 행은 남고 state만 excluded, 재계산해도 유지, 재발급 알림은 취소
        set_excluded(cur, aid, items["graduation_expected"]["id"], True)
        reconcile(cur, aid)
        reconcile(cur, aid)
        items = {r["doc_type"]: r for r in _items(cur, aid)}
        assert items["graduation_expected"]["state"] == "excluded"
        assert progress(list(items.values())) == (1, 1)
        assert "reissue_reminder" not in _kinds(cur, aid)

        # 사용자 추가: 보존·판정·중복 거부
        add_user_item(cur, aid, "english_speaking")
        add_user_item(cur, aid, "certificate", "ADsP")
        with pytest.raises(ValueError):
            add_user_item(cur, aid, "certificate", "ADsP")
        reconcile(cur, aid)
        reconcile(cur, aid)                                          # 여러 번 돌려도 같다
        rows = _items(cur, aid)
        users = [r for r in rows if r["origin"] == "user"]
        assert len(rows) == 5 and {r["label"] for r in users} == {"어학 말하기 성적표", "ADsP"}
        assert all(r["state"] == "missing" for r in users)

        # 금고에 ADsP를 넣고 재계산하면 사용자 항목이 ready
        cur.execute("INSERT INTO documents (user_id, doc_type, title, issued_on) VALUES (%s,'certificate','ADsP',%s)",
                    [uid, today_kst() - timedelta(days=30)])
        reconcile(cur, aid)
        adsp = next(r for r in _items(cur, aid) if r["label"] == "ADsP")
        assert adsp["state"] == "ready" and adsp["document_id"]

        # 다시 포함하면 재발급 필요로 돌아오고 알림도 다시 생긴다
        set_excluded(cur, aid, items["graduation_expected"]["id"], False)
        items = {r["label"]: r for r in _items(cur, aid)}
        assert items["졸업(예정)증명서"]["state"] == "reissue_needed"
        assert "reissue_reminder" in _kinds(cur, aid)

        with pytest.raises(ValueError):
            set_excluded(cur, aid + 999999, items["ADsP"]["id"], True)      # 다른 지원 건의 항목은 못 건드린다
