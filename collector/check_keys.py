"""고용24 OPEN-API 키 4개가 각각 쓸 수 있는지 한 번씩 찔러 본다.

1) 아래 APIS의 url / params를 고용24 OPEN-API 페이지의 각 API 명세서에서 옮겨 적는다.
   (authKey는 자동으로 넣으니 적지 않는다. 비워 둔 API는 건너뜀)
2) python check_keys.py
"""
import os
import xml.etree.ElementTree as ET

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

APIS = {
    # 이름: (.env 키 이름, 요청 URL, 필수 파라미터)
    "채용정보(상세)": ("WORK24_KEY_RECRUIT",
                  "https://www.work24.go.kr/cm/openApi/call/wk/callOpenApiSvcInfo210D01.do",
                  {"callTp": "D", "returnType": "XML", "infoSvc": "VALIDATION",
                   "wantedAuthNo": ""}),          # 테스트할 구인인증번호
    "공통코드-직종(2)": ("WORK24_KEY_COMMON_CODE",
                   "https://www.work24.go.kr/cm/openApi/call/wk/callOpenApiSvcInfo21L02.do",
                   {"returnType": "XML", "target": "CMCD", "dtlGb": "2"}),
    "공통코드-전공(6)": ("WORK24_KEY_COMMON_CODE",
                   "https://www.work24.go.kr/cm/openApi/call/wk/callOpenApiSvcInfo21L02.do",
                   {"returnType": "XML", "target": "CMCD", "dtlGb": "6"}),
    "직무정보": ("WORK24_KEY_JOB_DUTY", "", {}),      # TODO
    "강소기업": ("WORK24_KEY_SMALL_GIANT", "", {}),   # TODO
}


def check(name, env_name, url, params):
    key = os.environ.get(env_name)
    if not url:
        return f"[건너뜀] {name}: URL을 아직 안 적음"
    if not key:
        return f"[건너뜀] {name}: .env에 {env_name} 없음"
    try:
        r = requests.get(url, params={"authKey": key, **params}, timeout=15)
        os.makedirs("samples", exist_ok=True)
        safe = "".join(c if c.isalnum() else "_" for c in name)
        with open(f"samples/raw_{safe}.xml", "w", encoding="utf-8") as f:
            f.write(r.text)
    except requests.RequestException as e:
        return f"[실패] {name}: 연결 오류 {e}"
    body = r.text.strip()
    try:
        err = ET.fromstring(body).find(".//error")
        if err is not None and err.text:
            return f"[막힘] {name}: {err.text.strip()}"
    except ET.ParseError:
        pass  # XML이 아니면(JSON 등) 그냥 내용을 보여 줌
    return f"[OK] {name} (HTTP {r.status_code}): {body[:200]}"


if __name__ == "__main__":
    for name, (env_name, url, params) in APIS.items():
        print(check(name, env_name, url, params))
