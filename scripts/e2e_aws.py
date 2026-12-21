"""AWS 배포본(ALB 주소)에서 데모 시나리오를 HTTP로 끝까지 따라가 본다. 사용: python -m scripts.e2e_aws http://<ALB> <user_id>
시험 서류는 제목에 'e2e-'를 붙여 올리고 마지막에 지운다. 큐·DLQ 확인은 infra/e2e.sh가 맡는다."""
import re
import sys
import time

import requests

base, uid = sys.argv[1].rstrip("/"), sys.argv[2]
s = requests.Session()
fail = 0


def _blank_pdf() -> bytes:
    """Worker의 PDF 검증(pypdf로 페이지 수 확인)을 통과하는 1페이지 빈 PDF. 내용 없는 가짜 서류다."""
    import io
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def check(ok: bool, msg: str) -> None:
    global fail
    print(("  ✅ " if ok else "  ❌ ") + msg, flush=True)
    fail += 0 if ok else 1


def progress(html: str) -> str:
    m = re.search(r"필수 \d+개 중 \d+개 준비됨", html)
    return m.group(0) if m else "?"


r = s.get(f"{base}/health", timeout=10)
check(r.status_code == 200 and r.json().get("db") == "ok", f"/health 200, DB 연결 확인: {r.json()}")
r = s.post(f"{base}/users/select", data={"user_id": uid}, timeout=10)
check(r.status_code == 200 and "specbox_user" in s.cookies.keys(), "사용자 선택(쿠키 발급) 후 추천 화면으로 이동")

home = r.text
ids = re.findall(r"/postings/(\d+)", home)
check("[샘플]" in home and "한국수자원공사" in home and bool(ids), f"추천 목록 표시, 공고 링크 {len(set(ids))}개")
scores = re.findall(r"(\d{1,3})\s*점", home)
print(f"     목록의 점수 표기: {scores[:4]}")

pid = ids[0]
r = s.get(f"{base}/postings/{pid}", timeout=10)
check(r.status_code == 200 and "공공데이터포털" in r.text and "원문" in r.text, f"공고 상세 {pid}: 출처 문구와 원문 링크 표시")

r = s.post(f"{base}/role-b/postings/{pid}/apply", timeout=15)
m = re.search(r"/applications/(\d+)", r.url)
check(r.status_code == 200 and bool(m), f"지원 등록 → 체크리스트 화면 {r.url.replace(base, '')}")
aid = m.group(1) if m else None
before = progress(r.text)
print(f"     체크리스트 진행률(업로드 전): {before}")
check("제출서류는 공고문을 기준으로 확인하세요" in r.text, "체크리스트에 공고문 기준 안내 문구 표시")

title = f"e2e-{int(time.time())}"
r = s.post(f"{base}/vault", data={"doc_type": "certificate", "title": title, "issued_on": time.strftime("%Y-%m-%d")},
           files={"file": ("e2e.pdf", _blank_pdf(), "application/pdf")}, timeout=30)
check(r.status_code == 200 and title in r.text, f"서류 업로드 완료(Web → S3 PUT, Service 엔드포인트): {title}")
doc = re.search(r"/vault/(\d+)/edit[^<]*", r.text)
m = re.search(rf"{re.escape(title)}.*?/vault/(\d+)/(?:edit|delete)", r.text, re.S)
doc_id = m.group(1) if m else None
print(f"     process_document 작업이 큐에 들어감(문서 id {doc_id}). 큐·DLQ 확인은 infra/e2e.sh")
if aid:
    r = s.get(f"{base}/applications/{aid}", timeout=10)
    print(f"     체크리스트 진행률(업로드 후): {progress(r.text)}")
print(f"DOC_ID={doc_id or ''}")
sys.exit(1 if fail else 0)
