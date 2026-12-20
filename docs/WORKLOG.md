# 작업 로그

형식은 `CLAUDE.md` 8절. 보고서의 "구현 과정"·"트러블슈팅" 절 재료다.

## ~2026-11 설계와 주제 확정 (요약)
- 주제 변천: 이미지 리사이징 → 썸네일 추천 → CCTV 비식별화 → 취준생 서류 금고 → **스펙박스(공고 추천 + 제출서류 체크리스트)**. 교수님 승인(2026-11-06).
- 인프라 단순화: Shared VPC(로그용)와 Transit Gateway 제거. 3 VPC + Peering 2개로 확정.
- Auto Scaling 근거 수정: "채용 시즌 사용자 트래픽" 전제를 교수님이 반려 → **매일 배치(수집·추천·알림)** 기준으로 변경.

## 2026-11-27 데이터 소스 전환
- 고용24 OPEN-API(채용정보 목록·상세, 공통코드)가 모두 `개인회원은 사용할 수 없는 OPEN-API입니다.` 응답.
- 공공데이터포털 「재정경제부_공공기관 채용정보 조회서비스」(15125273)로 전환. 자동승인, JSON, 이용허락범위 제한 없음.
- 결과: 서비스 대상이 공공기관 취준생으로 좁아짐. 제출서류 전용 필드가 없어 "자동 후보 + 사용자 보정" 방식으로 변경, `checklist_items`에 `label/origin/optional/evidence`, 상태 `excluded` 추가.
- [x] 캡처: `docs/evidence/trouble_shooting/API_ERROR.png`, `API_신청.png`, `API_alio_test.png`

### 트러블슈팅
- `.env`에 키가 있는데 "없음" → venv 비활성으로 python-dotenv 미설치 상태였음. 절대 경로로 `.env` 로드하도록 수정.
- 스키마 파일 없이 compose up → Docker가 `schema.sql`을 디렉터리로 만들어 DB 기동 실패. `down -v` 후 파일 생성.

## 2026-12-01 수집기 A-0~A-7
- A-3~5: `clean_text`(`\r\n` 통일, 줄머리 `0 `→`•`, `re.M`), `parse_ymd`(응답 YYYYMMDD ↔ 요청 YYYY-MM-DD 불일치), `to_posting`.
- A-6~7: 제출서류 후보 추출. sn=307319 → 자격증 13개(택1), 경력증명서, 취업지원대상자 증명서(해당자).
- A-0~2: API 호출 2단계 검사(HTTP 상태 + body `resultCode`), 네트워크 에러만 재시도, 목록 페이지 수집(9건·1회), 상세(첨부 4개).
- 확인: 목록 응답의 `files`/`steps`는 빈 배열 → 증분 수집(새 sn만 상세) 결정.

### 트러블슈팅
- 자격증 정규식이 소제목 `[전기·기계·통신기사-기계분야]`의 "통신기사", 분류 라벨 `(산업기사)`의 "산업기사"를 잡음 → findall 전에 `(...)`·`[...]` 제거.
- `졸업(예정)증명서`가 graduation_expected와 graduation 규칙에 동시 매칭 → graduation_expected가 있으면 graduation 건너뜀.
- `resultCode`를 문자열 `"200"`과 비교해 성공 응답도 실패 처리 → 실제 값은 정수. `str()`로 맞춰 비교.
- 페이지 테스트 중 IndexError → 테스트 코드에서 page 변수를 잘못 바꾼 실수.

## 2026-12-20 [P0-A1] 수집기를 parse.py / fetch.py로 분리
- `collector/alio_collector.py` → `collector/parse.py`(순수 함수: clean_text, parse_ymd, to_posting, extract_required_docs, find_line, make_doc)와 `collector/fetch.py`(API 호출)로 분리. 파서가 키·DB 없이 import·테스트되도록 `DATA_GO_KR_KEY` 읽기를 import 시점에서 호출 시점으로 옮겼다.
- 수집기는 DB에 쓰지 않는 설계(CLAUDE.md 5절)라 `get_conn`/`known_source_ids`/`upsert_posting` 스텁(pymysql)은 fetch.py에 옮기지 않았다. upsert는 P0-A3 `worker/jobs/ingest.py`에서 한다.
- `call()`의 HTTP·네트워크 예외 메시지에 `serviceKey`가 URL로 실려 나오던 것을 `_mask()`로 가렸다(CLAUDE.md 3절).
- 의존성: `pytest` 추가(테스트 실행용, venv에 없었음).
- 확인 방법: `python -m collector.fetch --offline` 출력이 분리 전 `alio_collector.py --offline`과 동일(diff 없음). `pytest -q` 10 passed — sn=307319 자격증 13개(통신기사·산업기사 없음), 경력증명서, 취업지원대상자(optional), 졸업(예정)/졸업 중복 없음, `parse_ymd("2026-12-01") is None`, serviceKey 마스킹.
- [ ] 캡처: `python -m collector.fetch --offline`의 `required_docs` 출력(sn=307319), pytest 통과 화면

### 트러블슈팅
- `pytest -q`가 `collector/test_alio_api.py`를 테스트로 수집 → import 시점에 실제 API를 호출(호출 한도 소모)하고 `samples/alio_*.json`을 오늘 응답으로 덮어씀(sn 307319 → 308048, 회귀 테스트 깨짐). `git checkout -- samples/`로 복구, `pytest.ini`에 `testpaths = tests`를 두어 재발 방지. 교훈: 모듈 최상위에서 API를 부르는 스크립트에 `test_` 접두사를 쓰지 말 것.

## 2026-12-20 [P0-A4] 키워드 추출 `extract_keywords`
- `collector/parse.py`에 `extract_keywords(posting)` 추가, 사전은 `collector/keywords.py`(IT 기술·자격증·어학 약 55개). 순서는 자격증(최대 3) → 사전 매칭(제목·응시자격·전형방법) → NCS 직무명, 최대 8개.
- 우대사항(`preference_*`)은 검색 대상에서 뺐다 — 취업지원대상자·장애인 같은 사회형평 목록이라 역량 키워드가 아니다(SPEC 2절). 자격증은 `extract_required_docs`와 같은 괄호 전처리를 써서 통신기사·산업기사가 안 섞인다.
- 영문 토큰은 앞뒤 영문자 경계로 매칭해 `SQLD` 안의 `SQL`을 따로 잡지 않는다.
- 확인 방법: `pytest -q` 12 passed. sn=307319 → `['에너지관리기사','공조냉동기계기사','건축설비기사','경비.청소','정보통신']`, 사회형평 문구 없음. 샘플 목록 5건도 출력 확인(수자원공사 AI 인턴 → 빅데이터·데이터 분석·인공지능 등).
- 가정: NCS 직무명이 많은 공고에서 NCS가 8칸을 다 차지해 사전 매칭이 밀리는 문제가 있어 NCS를 마지막에 둠. 대신 그런 공고는 `정보통신`이 잘릴 수 있는데, NCS 일치는 추천 점수에서 `ncs_codes`로 따로 계산하므로 영향 없다.
- [ ] 캡처: 공고별 `extract_keywords` 출력(위 5건)
