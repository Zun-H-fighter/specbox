"""공공데이터포털 '공공기관 채용정보 조회서비스'(재정경제부, 15125273) 테스트

1) 목록조회 → 2) 첫 공고 상세조회. 응답 구조를 모르니 키 이름을 그대로 찍어서 확인한다.
.env: DATA_GO_KR_KEY=<공공데이터포털 일반 인증키(Decoding)>
응답 원문은 samples/alio_list.json, samples/alio_detail.json 에 저장.
"""
import json
import os
import sys

import requests
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

BASE = "https://apis.data.go.kr/1051000/recruitment"
# ★ 아래 두 경로는 추측이다. 데이터포털 API 페이지의 각 오퍼레이션 '요청주소'로 확인해서 고칠 것.
LIST_PATH = "list"
DETAIL_PATH = "detail"

KEY = os.environ.get("DATA_GO_KR_KEY") or sys.exit(".env에 DATA_GO_KR_KEY 없음")


def call(path, params, save_as):
    r = requests.get(f"{BASE}/{path}", params={"serviceKey": KEY, "resultType": "json", **params},
                     timeout=20)
    print(f"  HTTP {r.status_code}  {r.url.replace(KEY, '***')}")
    os.makedirs("samples", exist_ok=True)
    Path(save_as).write_text(r.text, encoding="utf-8")
    try:
        return r.json()
    except ValueError:
        print("  JSON 아님:", r.text[:300])
        return None


def find_items(data):
    """result가 리스트면 그대로, 딕셔너리 안에 리스트가 있으면 그걸 반환"""
    res = data.get("result") if isinstance(data, dict) else None
    if isinstance(res, list):
        return res
    if isinstance(res, dict):
        for v in res.values():
            if isinstance(v, list):
                return v
    return []


print("[1] 목록조회 (진행 중 공고, NCS 정보통신, 신입)")
lst = call(LIST_PATH, {"numOfRows": 5, "pageNo": 1, "ongoingYn": "Y",
                       "ncsCdLst": "R600020", "recrutSe": "R2010"}, "samples/alio_list.json")
if not lst:
    sys.exit()
print("  resultCode:", lst.get("resultCode"), "| resultMsg:", lst.get("resultMsg"),
      "| totalCount:", lst.get("totalCount"))
items = find_items(lst)
if not items:
    sys.exit("  목록이 비었거나 구조가 다름 → samples/alio_list.json 열어서 확인")
print("  첫 공고 필드:", ", ".join(items[0].keys()))
for it in items:
    print("   -", json.dumps(it, ensure_ascii=False)[:160])

sn = items[0].get("recrutPblntSn") or items[0].get("sn")
if not sn:
    sys.exit("  일련번호 필드 이름을 못 찾음 → 위 필드 목록에서 골라 sn 자리에 넣기")
print(f"[2] 상세조회 sn={sn}")
dtl = call(DETAIL_PATH, {"sn": sn}, "samples/alio_detail.json")
if dtl:
    print("  resultCode:", dtl.get("resultCode"), "| resultMsg:", dtl.get("resultMsg"))
    res = dtl.get("result")
    if isinstance(res, dict):
        print("  상세 필드:", ", ".join(res.keys()))
    print("  → 제출서류·응시자격·첨부파일 관련 필드가 있는지 samples/alio_detail.json 확인")
