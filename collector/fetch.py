"""공고 수집기: 공공기관 채용정보 조회서비스(data.go.kr 15125273) API 호출.

수집기는 Service VPC에서 돌고 DB 접근 권한이 없다(CLAUDE.md 5절). 그래서 여기에는 DB 코드가 없다.
목록/상세 호출만 하고, 저장·큐 발행(P0-A2)은 이 파일의 main에서 이어서 만든다.
하루 한도: 목록 1,000 / 상세 1,000 → 새 sn만 상세를 부른다(증분 수집).
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

from collector.parse import extract_required_docs, to_posting
from common.jobs_queue import send_job
from common.postings_store import get_json, put_json

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

BASE = "https://apis.data.go.kr/1051000/recruitment"

# 추천 대상 필터 (코드정의서 참조)
LIST_FILTER = {
    "ongoingYn": "Y",
    "ncsCdLst": "R600020",    # 정보통신
    "recrutSe": "R2010",      # 신입
    "replmprYn": "N",         # 대체인력 제외
}
PAGE_SIZE = 100               # 한 번에 많이 받아서 호출 수 줄이기


def _api_key() -> str:
    return os.environ["DATA_GO_KR_KEY"]  # 없으면 KeyError로 바로 죽는 게 맞음 (import 시점이 아니라 호출 시점)


def _mask(msg: str) -> str:
    """예외·로그 문자열에서 serviceKey 값을 가린다 (CLAUDE.md 3절)."""
    msg = re.sub(r"(serviceKey=)[^&\s]+", r"\1***", msg)
    key = os.environ.get("DATA_GO_KR_KEY")
    return msg.replace(key, "***") if key else msg


# ---------------------------------------------------------------- API 호출

def call(path: str, params: dict) -> dict:
    url = f"{BASE}/{path}"
    params = {"serviceKey": _api_key(), "resultType": "json"} | params
    for i in range(3):
        try:
            r = requests.get(url, params=params, timeout=10)
            break                                    # 성공 시 루프 탈출
        except requests.RequestException as e:
            if i == 2:
                raise RuntimeError(f"요청 실패: {_mask(str(e))}") from None  # URL의 키 노출 방지
            time.sleep(2**i)                         # 1초, 2초 기다렸다 재시도

    try:
        r.raise_for_status()                         # 1단계: HTTP 상태 확인
    except requests.HTTPError as e:
        raise RuntimeError(f"HTTP 오류: {_mask(str(e))}") from None
    try:
        data = r.json()
    except ValueError:
        raise RuntimeError(f"JSON 아님: {_mask(r.text[:200])}")  # 키 오류 시 XML로 올 때 있음
    if str(data.get("resultCode")) != "200":         # 2단계: body 안의 결과 코드(정수 200으로 옴)
        raise RuntimeError(f"API error: {data.get('resultCode')}: {data.get('resultMsg')}")
    return data


def fetch_list_all() -> tuple[list[dict], int]:
    page, items, calls = 1, [], 0
    while True:
        data = call("list", {**LIST_FILTER, "numOfRows": PAGE_SIZE, "pageNo": page})
        calls += 1
        items += data["result"] or []
        if page * PAGE_SIZE >= data.get("totalCount", 0):
            break
        if page > 50:
            break  # 안전장치: 50 이상이면 무한루프 의심
        page += 1
    return items, calls


def fetch_detail(sn: int) -> dict:
    return call("detail", {"sn": sn})["result"]


# ---------------------------------------------------------------- main

KNOWN_SN_KEY = "state/known_sn.json"   # Worker가 ingest 후 갱신한다 (수집기는 DB를 못 보므로)


def main() -> None:
    """목록 → S3 list.json → 새 sn만 상세 → {sn}.json → ingest_postings 메시지. DB에는 쓰지 않는다."""
    t0 = time.time()
    day = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")   # KST 날짜
    known = set(get_json(KNOWN_SN_KEY, default=[]))

    items, list_calls = fetch_list_all()
    list_key = f"raw/{day}/list.json"
    put_json(list_key, {"fetched_at": datetime.now(timezone.utc).isoformat(), "result": items})

    new_sns = [i["recrutPblntSn"] for i in items if i["recrutPblntSn"] not in known]
    detail_keys = []
    for sn in new_sns:                      # 하나라도 실패하면 예외로 끝낸다(메시지 안 보냄, 다음 실행에서 재시도)
        key = f"raw/{day}/{sn}.json"
        put_json(key, {"result": fetch_detail(sn)})
        detail_keys.append(key)

    # 기존 공고의 마감일·제목 변경도 반영해야 하므로 신규가 0건이어도 보낸다(upsert는 멱등).
    send_job("ingest_postings", {"s3_key": list_key, "detail_keys": detail_keys})
    print(f"[collector] list_calls={list_calls} detail_calls={len(detail_keys)} "
          f"new={len(new_sns)} elapsed={time.time() - t0:.1f}s")


if __name__ == "__main__":
    if "--offline" in sys.argv:     # 저장된 샘플로 파싱 확인 (API 호출 없음)
        item = json.load(open("samples/alio_detail.json", encoding="utf-8"))["result"]
        p = to_posting(item)
        print({k: (v[:60] if isinstance(v, str) else v) for k, v in p.items() if k != "raw_json"})
        print(json.dumps(extract_required_docs(p), ensure_ascii=False, indent=1))
    elif "--api" in sys.argv:       # 실제 API 2회 호출 확인
        items, calls = fetch_list_all()
        print(f"목록 {len(items)}건, 호출 {calls}회")
        d = fetch_detail(items[0]["recrutPblntSn"])
        print(d["instNm"], len(d["files"]), "개 첨부")
    else:
        main()
