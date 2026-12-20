"""공고 상세 화면용 변환 (DB 없는 순수 함수)."""
import json
from urllib.parse import urlsplit

from app.codes import EDU, NCS, REGIONS

FILE_TYPE_LABEL = {"A": "공고문", "B": "입사지원서", "C": "직무기술서", "Z": "기타"}
SOURCE_NOTICE = "출처: 공공데이터포털 재정경제부_공공기관 채용정보 조회서비스"


def safe_http_url(value) -> str:
    """http(s) 링크만 허용(javascript: 등 차단). 아니면 빈 문자열."""
    try:
        u = urlsplit(str(value or ""))
        return str(value) if u.scheme in ("http", "https") and u.hostname and not u.username else ""
    except ValueError:
        return ""


def _json(v, default):
    if v is None:
        return default
    return json.loads(v) if isinstance(v, (str, bytes, bytearray)) else v


def file_groups(files_raw) -> list[dict]:
    """첨부파일을 종류별로: [{"type","label","files":[{"name","url"}]}]. 공고문(A)이 항상 앞. 안전하지 않은 링크는 뺀다."""
    groups: dict[str, list[dict]] = {}
    for f in _json(files_raw, []):
        url = safe_http_url(f.get("url"))
        if url:
            groups.setdefault(f.get("type") or "Z", []).append({"name": f.get("name") or "첨부파일", "url": url})
    order = sorted(groups, key=lambda t: "ABCZ".index(t) if t in "ABCZ" else 9)
    return [{"type": t, "label": FILE_TYPE_LABEL.get(t, "기타"), "files": groups[t]} for t in order]


def names(codes_csv: str | None, table: dict[str, str]) -> list[str]:
    return [table.get(c.strip(), c.strip()) for c in (codes_csv or "").split(",") if c.strip()]


def view(posting: dict) -> dict:
    """DB 행 → 템플릿용 값(코드→이름, JSON 해석)."""
    return {
        **posting,
        "keywords": _json(posting.get("keywords"), []),
        "required_docs": _json(posting.get("required_docs"), []),
        "file_groups": file_groups(posting.get("files")),
        "source_link": safe_http_url(posting.get("source_url")),
        "ncs_list": names(posting.get("ncs_codes"), NCS),
        "region_list": names(posting.get("region_codes"), REGIONS),
        "edu_list": names(posting.get("edu_codes"), EDU),
    }
