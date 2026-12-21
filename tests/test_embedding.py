"""P1-A6 임베딩 재순위 — 모델 없이 순수 함수와 가짜 인코더로 검증."""
import pytest

from worker import embedding as emb
from worker.jobs import recommend


def test_cosine_기본():
    assert emb.cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert emb.cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert emb.cosine([1, 0], [-1, 0]) == pytest.approx(-1.0)
    assert emb.cosine([0, 0], [1, 1]) == 0.0              # 영벡터는 0 (0으로 나누지 않음)


def test_blend_가중과_범위():
    assert emb.blend(0.8, 0.5) == pytest.approx(0.7 * 0.8 + 0.3 * 0.5, abs=1e-4)
    assert emb.blend(0.8, -0.9) == pytest.approx(0.7 * 0.8, abs=1e-4)      # 음수 유사도는 0으로 자른다
    assert emb.blend(1.0, 1.0) == 1.0 and emb.blend(0.0, 0.0) == 0.0


def test_문장_만들기는_개인정보를_쓰지_않는다():
    s = emb.profile_sentence({"major": "컴퓨터공학", "skills": ["정보처리기사"], "desired_fields": {"ncs": ["R600020"]},
                              "email": "a@b.c", "name": "김정보"})
    assert "컴퓨터공학" in s and "정보처리기사" in s and "정보통신" in s
    assert "a@b.c" not in s and "김정보" not in s
    p = emb.posting_sentence({"title": "AI 인턴", "ncs_names": "정보통신", "qualification_raw": "학력무관\n  " + "가" * 1000})
    assert p.startswith("AI 인턴. 학력무관") and len(p) < 450


def test_기본은_꺼져_있다(monkeypatch):
    monkeypatch.delenv("EMBEDDING_MODE", raising=False)
    assert emb.enabled() is False
    monkeypatch.setenv("EMBEDDING_MODE", "ON")
    assert emb.enabled() is True


class FakeCur:
    def __init__(self, users, postings):
        self.users, self.postings, self.saved, self._q = users, postings, [], ""
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, q, args=None): self._q = q
    def fetchall(self): return self.users if "FROM users" in self._q else self.postings
    def executemany(self, q, rows): self.saved = rows


class FakeConn:
    def __init__(self, cur): self.cur = cur
    def cursor(self): return self.cur
    def commit(self): pass


def _handle(monkeypatch, mode, vectors):
    monkeypatch.setenv("EMBEDDING_MODE", mode)
    users = [{"id": 1, "major": "컴퓨터공학", "desired_fields": {"ncs": ["R600020"]}, "skills": []}]
    postings = [{"id": i, "title": f"공고{i}", "ncs_codes": "R600020", "ncs_names": "정보통신", "region_codes": "",
                 "edu_codes": "R7010", "keywords": [], "qualification_raw": ""} for i in (10, 11)]
    cur = FakeCur(users, postings)
    monkeypatch.setattr(emb, "load_encoder", lambda: (lambda texts: [vectors[t] for t in texts]))
    recommend.handle({"user_ids": None}, FakeConn(cur))
    return {r[1]: (float(r[2]), r[3]) for r in cur.saved}


def test_handle_on이면_유사한_공고가_앞선다_off면_그대로(monkeypatch):
    vec = {emb.profile_sentence({"major": "컴퓨터공학", "skills": [], "desired_fields": {"ncs": ["R600020"]}}): [1, 0],
           emb.posting_sentence({"title": "공고10", "ncs_names": "정보통신"}): [1, 0],      # 같은 방향
           emb.posting_sentence({"title": "공고11", "ncs_names": "정보통신"}): [0, 1]}      # 직각
    off = _handle(monkeypatch, "off", vec)
    on = _handle(monkeypatch, "on", vec)
    assert off[10][0] == off[11][0] and "similarity" not in off[10][1]       # 꺼져 있으면 규칙 점수만
    assert on[10][0] > on[11][0] and '"similarity"' in on[10][1]
    assert on[10][0] == pytest.approx(0.7 * off[10][0] + 0.3, abs=1e-3)
