from scripts.apply_schema import EXPECTED, SCHEMA, split_statements


def test_스키마가_테이블_7개_CREATE문으로_나뉜다():
    st = split_statements(SCHEMA.read_text(encoding="utf-8"))
    assert len(st) == 7 and all(s.upper().startswith("CREATE TABLE") for s in st)
    names = [s.split()[2].strip("`") for s in st]
    assert sorted(names) == sorted(EXPECTED)


def test_주석의_세미콜론은_무시():
    assert split_statements("-- a; b\nCREATE TABLE t (id INT);\n") == ["CREATE TABLE t (id INT)"]
