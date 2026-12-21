from datetime import date

from scripts.seed_demo_extra import build_rows


def test_가상_공고는_표시가_있고_서류_후보_형식이_맞다():
    rows = build_rows(date(2026, 12, 21))
    assert len(rows) == 3 and len({r["source_id"] for r in rows}) == 3
    for r in rows:
        assert "[샘플]" in r["title"] and "가상 공고" in r["title"]
        assert r["deadline"] > date(2026, 12, 21)
        for d in r["required_docs"]:
            assert {"doc_type", "label", "rule", "optional", "evidence"} <= set(d)


def test_근거는_공고_본문의_문장을_그대로_인용한다():
    for r in build_rows(date(2026, 12, 21)):
        for d in r["required_docs"]:
            assert d["evidence"] in r["qualification_raw"]
            assert "샘플" not in d["evidence"]      # 일률적인 안내 문구가 아니라 공고 문장이어야 한다
