"""고용24 채용정보 API 테스트: 1) 목록(callTp=L) 2) 목록 첫 공고로 상세(callTp=D)

python test_recruit_api.py              # 실제 호출 (.env의 WORK24_KEY_RECRUIT 사용)
python test_recruit_api.py --file x.xml # 저장해 둔 목록 응답 XML로 파싱만 테스트
응답 원문은 samples/raw_list.xml, samples/raw_detail.xml 로 저장된다.
"""
import os
import sys
import xml.etree.ElementTree as ET

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

LIST_URL = "https://www.work24.go.kr/cm/openApi/call/wk/callOpenApiSvcInfo210L01.do"
DETAIL_URL = "https://www.work24.go.kr/cm/openApi/call/wk/callOpenApiSvcInfo210D01.do"
LIST_FIELDS = ["wantedAuthNo", "company", "title", "career", "minEdubg",
               "region", "regDt", "closeDt", "infoSvc", "jobsCd", "wantedInfoUrl"]


def call(url, params, save_as):
    key = os.environ.get("WORK24_KEY_RECRUIT")
    if not key:
        sys.exit(".env에 WORK24_KEY_RECRUIT 없음")
    r = requests.get(url, params={"authKey": key, "returnType": "XML", **params}, timeout=15)
    print(f"  HTTP {r.status_code}  {r.url.replace(key, '***')}")
    os.makedirs("samples", exist_ok=True)
    with open(save_as, "w", encoding="utf-8") as f:
        f.write(r.text)
    return r.text


def api_error(xml_text):
    """<GO24><error>..</error></GO24> 형태면 메시지 반환, 아니면 None"""
    try:
        err = ET.fromstring(xml_text).find(".//error")
    except ET.ParseError:
        return "XML이 아님: " + xml_text[:200]
    return err.text.strip() if err is not None and err.text else None


def parse_list(xml_text):
    root = ET.fromstring(xml_text)
    total = root.findtext("total")
    items = []
    for w in root.iter("wanted"):
        items.append({f: (w.findtext(f) or "").strip() for f in LIST_FIELDS})
    return total, items


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--file":
        list_xml = open(sys.argv[2], encoding="utf-8").read()
    else:
        print("[1] 목록 API")
        list_xml = call(LIST_URL, {"callTp": "L", "startPage": 1, "display": 5,
                                   "keyword": "클라우드"}, "samples/raw_list.xml")
    err = api_error(list_xml)
    if err:
        print(f"  [막힘] 목록: {err}")
        return
    total, items = parse_list(list_xml)
    print(f"  [OK] 총 {total}건 중 {len(items)}건")
    for it in items:
        print(f"   - {it['wantedAuthNo']} | {it['company']} | {it['title']} | 마감 {it['closeDt']} | {it['infoSvc']}")

    if len(sys.argv) == 3:
        return
    target = next((it for it in items if it["infoSvc"] == "VALIDATION"), None)
    if not target:
        print("[2] 상세 API: VALIDATION 공고가 목록에 없어 건너뜀")
        return
    print(f"[2] 상세 API ({target['wantedAuthNo']})")
    detail_xml = call(DETAIL_URL, {"callTp": "D", "infoSvc": "VALIDATION",
                                   "wantedAuthNo": target["wantedAuthNo"]},
                      "samples/raw_detail.xml")
    err = api_error(detail_xml)
    if err:
        print(f"  [막힘] 상세: {err}")
    else:
        sub = ET.fromstring(detail_xml).findtext(".//submitDoc")
        print(f"  [OK] 제출서류: {sub}")


if __name__ == "__main__":
    main()
