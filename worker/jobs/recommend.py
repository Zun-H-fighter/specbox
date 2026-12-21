"""recommend_batch: 규칙 기반 추천 점수 (P0-A5, SPEC 4-A).

점수 = NCS 일치 0.4 + 키워드(사용자 skills ∩ 공고 keywords) 0.3 + 지역 0.15 + 학력 충족 0.15
       − (제목·직무명에 희망 분야 단서가 전혀 없으면) 0.2,  결과는 0~1로 자른다.
NCS 코드만으로는 시설미화원 공고가 통신기사 분야 때문에 정보통신으로 잡히는 오탐이 있어 감점으로 눌러 준다.
score_posting은 DB 없이 돌아가는 순수 함수다.
"""
import json
import re
import time

from worker import embedding
from datetime import datetime, timedelta, timezone

W_NCS, W_KEYWORD, W_REGION, W_EDU, PENALTY = 0.4, 0.3, 0.15, 0.15, 0.2
KEYWORD_FULL_HITS = 2          # 일치 키워드 2개 이상이면 키워드 점수 만점
EDU_ANY = "R7010"              # 학력무관 (샘플에서 확인된 값)

# 희망 NCS 분야별로 "제목에 이런 말이 있으면 그 분야 공고"라고 볼 단서. 없는 분야는 감점하지 않는다(판단 불가).
# '통신'은 일부러 뺐다: 시설미화원 공고 제목에 '통신기사'가 들어 있어 오탐을 못 거른다.
# '개발'도 뺐다: 기관명 '우체국금융개발원'의 '개발원'에 걸린다 → '개발자'만 쓴다.
NCS_TITLE_HINTS = {
    "R600020": ["정보", "전산", "IT", "SW", "소프트웨어", "개발자", "시스템", "네트워크", "보안", "데이터",
                "AI", "인공지능", "디지털", "클라우드", "서버", "정보화", "프로그래머"],
}


def _csv(s: str | None) -> set[str]:
    return {x.strip() for x in (s or "").split(",") if x.strip()}


def _contains(text: str, term: str) -> bool:
    t = term.casefold()
    if re.fullmatch(r"[a-z0-9+#. ]+", t):      # 영문 단서는 단어 경계로 (예: 'it'이 'monitoring'에 걸리지 않게)
        return re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", text) is not None
    return t in text


def score_posting(user: dict, posting: dict) -> tuple[float, dict]:
    """user: {"desired_fields": {"ncs","regions","edu"}, "skills": [...]},
    posting: {"title","ncs_codes","ncs_names","region_codes","edu_codes","keywords": [...]}.
    반환: (점수 0~1, 근거 dict). 근거는 recommendations.matched_keywords(JSON)에 그대로 저장한다."""
    want = user.get("desired_fields") or {}
    skills = user.get("skills") or []
    kws = posting.get("keywords") or []

    ncs_hit = sorted(set(want.get("ncs") or []) & _csv(posting.get("ncs_codes")))
    kw_hit = [k for k in kws if any(k.casefold() == s.casefold() for s in skills)]
    region_hit = sorted(set(want.get("regions") or []) & _csv(posting.get("region_codes")))
    edu_codes = _csv(posting.get("edu_codes"))
    edu_ok = bool(edu_codes) and (EDU_ANY in edu_codes or want.get("edu") in edu_codes)

    score = (W_NCS if ncs_hit else 0.0)
    score += W_KEYWORD * min(1.0, len(kw_hit) / KEYWORD_FULL_HITS)
    score += W_REGION if region_hit else 0.0
    score += W_EDU if edu_ok else 0.0

    # 감점: 제목 + (NCS 분류명이 아닌) 키워드에 희망 분야 단서가 하나도 없을 때
    terms = [h for code in want.get("ncs") or [] for h in NCS_TITLE_HINTS.get(code, [])]
    penalized = False
    if terms:
        ncs_names = _csv(posting.get("ncs_names"))
        text = " ".join([posting.get("title") or ""] + [k for k in kws if k not in ncs_names]).casefold()
        terms += list(skills)
        penalized = not any(_contains(text, t) for t in terms)
        if penalized:
            score -= PENALTY

    score = round(min(1.0, max(0.0, score)), 4)
    return score, {"keywords": kw_hit, "ncs": ncs_hit, "regions": region_hit, "edu_ok": edu_ok,
                   "penalized": penalized}


# ---------------------------------------------------------------- 작업 핸들러

def _json(v):
    return json.loads(v) if isinstance(v, (str, bytes)) else v


def handle(payload: dict, conn, today=None) -> dict:
    """payload: {"user_ids": [..] | None(전체)}. 마감 안 지난 공고 전부에 대해 점수를 다시 계산해 upsert."""
    t0 = time.time()
    today = today or datetime.now(timezone(timedelta(hours=9))).date()
    user_ids = payload.get("user_ids")
    with conn.cursor() as cur:
        if user_ids:
            cur.execute(f"SELECT id, major, desired_fields, skills FROM users WHERE id IN ({','.join(['%s'] * len(user_ids))})",
                        list(user_ids))
        else:
            cur.execute("SELECT id, major, desired_fields, skills FROM users")
        users = cur.fetchall()
        cur.execute("SELECT id, title, ncs_codes, ncs_names, region_codes, edu_codes, keywords, qualification_raw FROM postings "
                    "WHERE deadline IS NULL OR deadline >= %s", [today])
        postings = cur.fetchall()

        use_embed = embedding.enabled() and bool(users) and bool(postings)
        if use_embed:      # 모델은 배치당 한 번 로드하고 공고 벡터는 사용자 수와 무관하게 한 번만 계산한다
            encode = embedding.load_encoder()
            post_vecs = encode([embedding.posting_sentence(p) for p in postings])
        rows = []
        for u in users:
            user = {"major": u.get("major"), "desired_fields": _json(u["desired_fields"]) or {}, "skills": _json(u["skills"]) or []}
            user_vec = encode([embedding.profile_sentence(user)])[0] if use_embed else None
            for i, p in enumerate(postings):
                score, why = score_posting(user, {**p, "keywords": _json(p["keywords"]) or []})
                if use_embed:
                    sim = embedding.cosine(user_vec, post_vecs[i])
                    why["similarity"] = round(sim, 4)
                    score = embedding.blend(score, sim)
                rows.append((u["id"], p["id"], score, json.dumps(why, ensure_ascii=False)))
        if rows:
            cur.executemany(
                "INSERT INTO recommendations (user_id, posting_id, score, matched_keywords) VALUES (%s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE score = VALUES(score), matched_keywords = VALUES(matched_keywords), "
                "computed_at = CURRENT_TIMESTAMP", rows)
    conn.commit()
    print(f"[recommend] users={len(users)} postings={len(postings)} embedding={'on' if use_embed else 'off'} elapsed={time.time() - t0:.1f}s")
    return {"users": len(users), "postings": len(postings)}
