"""ingest_postings: S3(postings) 원문 → 파싱 → postings upsert → known_sn.json 갱신 → recommend_batch.

멱등: UNIQUE(source, source_id) + upsert. 같은 메시지를 두 번 처리해도 행 수·내용이 같다.
upsert 함정(SPEC 3-2): 목록 응답의 files는 항상 []라서, 목록 데이터로는 files·raw_json을 갱신하지 않는다.
"""
import json
import time

from collector.fetch import KNOWN_SN_KEY
from collector.parse import extract_keywords, extract_required_docs, to_posting
from common.jobs_queue import send_job
from common.postings_store import get_json, put_json

# 코드가 정한 컬럼 이름만 f-string에 쓴다. 값은 전부 %s 파라미터.
_BASE_COLS = ["org_name", "title", "source_url", "opened_on", "deadline", "headcount", "ncs_codes",
              "ncs_names", "region_codes", "edu_codes", "hire_type_codes", "recrut_se",
              "qualification_raw", "preference_raw", "preference_tags", "process_raw",
              "required_docs", "keywords"]
_DETAIL_ONLY_COLS = ["files", "raw_json"]           # 상세에서만 믿을 수 있는 컬럼
_KEY_COLS = ["source", "source_id"]


def build_row(item: dict) -> dict:
    """API 응답 한 건 → postings 한 행(dict). DB 없이 테스트 가능."""
    p = to_posting(item)
    p["required_docs"] = json.dumps(extract_required_docs(p), ensure_ascii=False)
    p["keywords"] = json.dumps(extract_keywords(p), ensure_ascii=False)
    return p


def upsert_detail(cur, row: dict) -> None:
    """상세 기준 upsert: 모든 컬럼 갱신(collected_at 제외)."""
    cols = _KEY_COLS + _BASE_COLS + _DETAIL_ONLY_COLS
    update = ", ".join(f"{c} = VALUES({c})" for c in _BASE_COLS + _DETAIL_ONLY_COLS)
    sql = (f"INSERT INTO postings ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
           f"ON DUPLICATE KEY UPDATE {update}")
    cur.execute(sql, [row[c] for c in cols])


def update_from_list(cur, row: dict) -> int:
    """목록 기준 갱신: 이미 있는 공고만, files·raw_json은 건드리지 않는다. 바뀐 행 수가 아니라 존재 여부를 돌려준다."""
    sets = ", ".join(f"{c} = %s" for c in _BASE_COLS)
    cur.execute(f"UPDATE postings SET {sets} WHERE source = %s AND source_id = %s",
                [row[c] for c in _BASE_COLS] + [row["source"], row["source_id"]])
    cur.execute("SELECT 1 FROM postings WHERE source = %s AND source_id = %s",
                [row["source"], row["source_id"]])
    return 1 if cur.fetchone() else 0


def handle(payload: dict, conn) -> dict:
    t0 = time.time()
    list_items = (get_json(payload["s3_key"]) or {}).get("result") or []
    details = {}
    for key in payload.get("detail_keys") or []:
        item = get_json(key)["result"]              # 키가 없으면 예외 → 재시도/DLQ로
        details[item["recrutPblntSn"]] = item

    upserted = updated = skipped = 0
    with conn.cursor() as cur:
        for sn, item in details.items():
            upsert_detail(cur, build_row(item))
            upserted += 1
        for item in list_items:
            if item["recrutPblntSn"] in details:
                continue
            if update_from_list(cur, build_row(item)):
                updated += 1
            else:
                skipped += 1                        # DB에 없고 상세도 없음 → 넣지 않음(다음 수집에서 상세 호출)
    conn.commit()

    known = set(get_json(KNOWN_SN_KEY, default=[])) | set(details)   # 상세까지 저장된 sn만 known
    put_json(KNOWN_SN_KEY, sorted(known))
    send_job("recommend_batch", {"user_ids": None})  # None = 전체 사용자
    print(f"[ingest] upserted={upserted} updated={updated} skipped={skipped} "
          f"known={len(known)} elapsed={time.time() - t0:.1f}s")
    return {"upserted": upserted, "updated": updated, "skipped": skipped}
