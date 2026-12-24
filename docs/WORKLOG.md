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

## 2026-12-20 [P0-A2] 수집기 main (S3→큐, DB 미사용)
- `collector/fetch.py` main: 목록 → `raw/{KST날짜}/list.json` → `state/known_sn.json`에 없는 sn만 상세 → `{sn}.json` → `ingest_postings` 발행. 수집기는 DB에 쓰지 않는다(Service VPC 수집기는 RDS 접근 불가 설계). 상세 하나라도 실패하면 예외로 끝내 메시지를 보내지 않는다(다음 실행에서 재시도).
- 저장소·큐는 `STORAGE_MODE`/`QUEUE_MODE` 스위치(`common/postings_store.py`, `common/jobs_queue.py`; local은 `.storage/`, AWS는 S3/SQS). 레포 구조에 없는 `common/` 폴더를 새로 만든 이유: 수집기와 Worker가 같이 쓰는데 `app/storage.py`에 두면 서류 원본 코드와 섞이기 때문. (가정)
- 신규 0건이어도 `ingest_postings`를 보낸다(기존 공고의 마감일·제목 변경 반영, upsert는 멱등).
- 확인 방법: `pytest -q` 17 passed(API 대체: 첫 수집 전부 호출 / known이면 새 것만 / 전부 known이면 0 / 상세 실패 시 미발행). 실제 첫 수집 후 `.storage/postings/raw/2026-12-20/`에 `list.json`(2건), `307853.json`, `308007.json`, `queue/jobs.jsonl` 생성. 저장소에 `serviceKey` 문자열 없음.
- 오늘 필터 결과가 2건뿐이다(샘플 때는 9건). 마감·신규 공고 변동 때문으로 추정, 확인하지는 않았다.
- 알림: 수집이 **2번** 실행됐다(`jobs.jsonl` 요청 시각 17:51:18, 17:51:33 KST 기준 UTC 08:51). known_sn이 비어 있어 두 번 다 상세 2건을 호출했다(상세 호출 총 4회). 두 번째 수집의 `detail_calls=0`은 Worker가 `known_sn.json`을 갱신하는 A3 이후에 찍는다.
- [ ] 캡처: 첫 수집 출력 줄 `[collector] list_calls=1 detail_calls=2 new=2 ...` (사용자 터미널 캡처 — 확인 필요), A3 이후 두 번째 수집 `detail_calls=0`

### 트러블슈팅
- `tee docs/evidence/logs/...`가 실패 — `docs/evidence/logs/` 디렉터리가 없었다(기존 캡처 폴더는 `docs/evidence_A/`). 로그 파일이 저장되지 않아 `.storage` 상태를 증거 파일 `P0-A2_first_run_files.txt`로 대신 남김. 명령 안내에 `mkdir -p`가 빠진 내 실수.

## 2026-12-20 [P0-A3] ingest_postings 작업 (S3 원문 → DB upsert)
- `worker/jobs/ingest.py`: 상세가 있는 공고는 `INSERT … ON DUPLICATE KEY UPDATE`로 전부 갱신, 목록 데이터만 있는 공고는 이미 DB에 있을 때만 UPDATE하고 `files`·`raw_json`은 건드리지 않는다(목록의 `files`는 항상 `[]`라 상세 첨부가 지워지는 함정). 목록에만 있고 DB에 없는 공고는 넣지 않는다 → known에 안 들어가 다음 수집에서 상세를 부른다.
- 처리 후 `state/known_sn.json`에 상세까지 저장된 sn만 추가하고 `recommend_batch`를 발행한다. `recommend`는 P0-A5 전까지 로그만 남기는 자리표시자(성공 처리) — A5에서 교체.
- `worker/main.py --once`: 로컬 큐를 후속 메시지까지 처리. 핸들러 예외는 삼키지 않고 메시지를 큐에 남긴 채 실패한다.
- 확인 방법: `pytest -q` 19 passed(같은 메시지 2회 처리 후 행 수 1, 목록만의 갱신이 `files`를 보존). 실제 데이터: DB 0건 → `python -m worker.main --once`(같은 `ingest_postings` 메시지 2개 처리, `upserted=2` 두 번, `processed=4`) → `COUNT(*)`=2. 이어서 `python -m collector.fetch` 두 번째 수집 `list_calls=1 detail_calls=0 new=0` (첫 수집은 상세 2건 호출). 증거: `docs/evidence/logs/P0-A3_ingest.txt`, `P0-A2_second_run.txt`.
- 알림: 두 번째 수집이 쌓은 `ingest_postings` 메시지 1개가 큐에 아직 남아 있다(다음 `--once`에서 처리, 멱등이라 무해).
- 관찰: 오늘 공고 2건 중 우체국금융개발원(308007)은 응시자격에서 뽑힌 제출서류 후보가 0개, 국악방송(307853)은 자격증 1항목. 마감이 12/21·12/24라 데모 때는 이미 마감일 수 있다 → P0-C1 시드의 `source='sample'` 공고로 데모를 구성한다.
- [x] 캡처: `docs/evidence_A/DB 멱등성 증거1.png`, `증거2.png`, `docs/evidence/logs/P0-A3_ingest.txt`, `P0-A2_second_run.txt`
- [ ] 캡처(A2): 첫 수집 출력 줄은 터미널에 남아 있는지 사용자 확인 중

### 트러블슈팅
- `Unknown column 'org_name' in 'field list'` → 원인: 4주 전 만든 Docker 볼륨에 고용24 시절 옛 `postings` 스키마가 남아 있었음(`schema.sql`은 DB가 처음 만들어질 때만 적용). 7개 테이블 모두 0행임을 확인하고 `docker compose down -v` 후 `up -d db`. 교훈: 스키마를 바꾸면 반드시 `down -v`(CLAUDE.md 2절).
- `mysql` CLI 출력의 한글이 `???`로 보임 → 저장 문제가 아니라 클라이언트 문자셋. `--default-character-set=utf8mb4`로 조회하면 정상.
- Docker가 WSL에서 안 보임 → Docker Desktop 실행 + WSL integration 켜기(사람 작업).

## 2026-12-20 [P0-A5] 추천 점수 `recommend_batch` (규칙 기반)
- `worker/jobs/recommend.py`: `score_posting`(순수 함수) = NCS 일치 0.4 + 키워드(skills ∩ 공고 keywords, 2개 이상이면 만점) 0.3 + 지역 0.15 + 학력 0.15, 희망 분야 단서가 제목·키워드에 하나도 없으면 −0.2, 0~1로 자름. `handle`은 마감 안 지난 공고 × 대상 사용자 전부를 `recommendations`에 upsert(재실행해도 행 수 동일)하고 `[recommend] users=… postings=… elapsed=…s`를 남긴다(Worker ASG 스케줄 근거 자료).
- 왜 감점이 필요한가: NCS 코드만 보면 시설미화원 공고(sn=307319)가 통신기사 분야 때문에 정보통신(R600020)으로 잡힌다. 데모 사용자(정보통신·대전·대졸, skills 정보처리기사/Python/AWS) 기준 IT 공고 1.0 vs 시설미화원 0.35.
- `recommendations.matched_keywords`(JSON)에는 키워드 배열이 아니라 근거 객체 `{"keywords":[],"ncs":[],"regions":[],"edu_ok":bool,"penalized":bool}`를 저장한다. 화면(C3)은 `keywords`로 칩을, 나머지로 "왜 추천했는지"를 보여 준다.
- 가정: ① 학력 코드표를 몰라 순서를 가정하지 않고 "공고에 R7010(학력무관)이 있거나 사용자 학력 코드가 포함"이면 충족, 공고 학력 코드가 비어 있으면 미충족. ② 감점 단서 사전(`NCS_TITLE_HINTS`)은 정보통신(R600020)만 정의했고, 단서가 없는 분야는 감점하지 않는다. 단서에서 "통신"은 뺐다(시설미화원 공고 제목에 '통신기사'가 있어 오탐을 못 거름). ③ 감점 판정에서 NCS 분류명(`ncs_names`)은 제외한다(분류명 '정보통신'이 단서로 오인되지 않게). ④ 키워드 일치는 대소문자 무시 완전 일치(`SQL`이 `SQLD`에 안 걸리게).
- 확인 방법: `pytest -q` 26 passed (IT 공고 만점·근거, 시설미화원 < IT, 감점 단서, 영문 단어 경계, 학력, DB upsert 2회 후 1행).
- [ ] 캡처: C3 추천 목록에서 시설미화원 공고가 아래로 내려간 화면 (C3 완료 후; 시드에 sample 시설미화원 공고 포함)

## 2026-12-20 [P0-C1] 설정·DB 모듈, 코드표, 시드
- `app/settings.py`(모드 스위치), `app/db.py`(pymysql, DictCursor, 접속 정보는 환경변수), `app/codes.py`(코드표), `scripts/seed.py`(`python -m scripts.seed [--reset]`).
- 스키마: 컬럼 구조는 그대로이고 `desired_fields`(객체)·`skills`(문자열 배열)·`matched_keywords`(근거 객체) 형식을 `db/schema.sql` 주석과 SPEC 3-1절에 같은 커밋으로 반영.
- 시드: 데모 사용자 2명(김정보: 정보통신·대전/전북·대졸, 박경영: 경영·전북) + 가짜 서류 6건(졸업예정증명서는 150일 전 발급 → 재발급 필요, OPIc IM1 → 말하기 IM2 요구 시 재응시 필요 시연용) + `samples/`의 실제 응답 2건을 `source='sample'`로(시설미화원 307319, 수자원공사 AI 인턴 307285). 샘플 공고는 원본 마감이 이미 지나서 **마감일을 오늘 기준으로 옮기고** 제목에 `[샘플]`을 붙였다.
- 손으로 보강한 부분(보고서에 밝힐 것): AI 인턴 공고의 `required_docs`에 졸업(예정)증명서(3개월 이내)·OPIc IM2 이상 후보를 추가했다(evidence에 "(샘플) 데모용으로 손으로 추가한 후보"). 실제 공고에서 자동 추출된 것은 자격증 1항목뿐이라 체크리스트 상태 시연이 안 되기 때문.
- 확인 방법: 시드를 두 번 실행해도 users 2 / documents 6 / sample 공고 2 동일(멱등). `pytest -q` 27 passed(+시드 구성). 추천 점수(시드 직후): 김정보 AI 인턴 0.85 > 시설미화원 0.35, 박경영 0.70 > 0.15.
- 알아둘 점: `extract_required_docs`가 만드는 `graduation_expected`의 `rule`은 `{}`다(SPEC 3-3 예시의 `issued_within_months: 3` 없음). B1 `judge_item`은 규칙이 없으면 `ready`로 보게 되므로, 실제 공고로는 재발급 시연이 안 된다. 기본 규칙을 extractor에 넣을지(공고에 3개월 근거 없음) 결정이 필요 → 가정: 넣지 않고 시드의 손 보강 항목으로 시연하되 화면에 "샘플" 표시.
- [ ] 캡처: `python -m scripts.seed` 출력, 추천 점수 출력(시설미화원이 아래)

## 2026-12-20 [B 통합] feat/vault 병합과 연결 확인 (B 코드 일부 수정 — 팀원 이대복에게 알릴 것)
- 원격에 생긴 `feat/vault`(rinda1234, 커밋 73dcc98, 파일 27개 추가)를 `feat/collector`에 병합(`d2b393f`). 겹치는 파일은 빈 `__init__.py` 둘뿐이라 충돌 없음. B 이력은 보존했다.
- B 코드는 **옛 스키마(고용24 시절 `company`/`url`/`requirements_text`, 문자열 source_id, `label` 없음)** 기준으로 쓰여 있어 현재 `db/schema.sql`과 어긋났다. 다음을 최소 수정했다(템플릿은 그대로, SQL 별칭으로 흡수):
  - `app/role_b.py`, `worker/notify.py`: `org_name AS company`, `source_url AS url`, `qualification_raw AS requirements_text`.
  - `app/checklist.py`: `required_items`가 `label/optional/evidence`를 보존, `INSERT`에 NOT NULL인 `label`과 `origin='auto'`·`optional`·`evidence` 기록, **`judge_item`이 자격증 `rule.any_of_names`를 처리**(서류 title에 목록 중 하나가 들어 있어야 매칭 — 전엔 자격증 서류가 아무거나 하나만 있어도 `ready`가 됐다).
  - `scripts/seed_role_b.py`, `tests/test_role_b_mysql.py`: 컬럼명·숫자 `source_id`·`raw_json` 맞춤.
  - `app/main.py`: B 라우터를 마운트(`/role-b/*`, `/vault*`). `requirements.txt`에 `python-multipart`(폼·업로드), `httpx`(웹 테스트) 추가.
- 확인 방법: `pytest -q` 58 passed(`B_TEST_MYSQL=1`로 실제 MySQL 통합 테스트 포함). 실제 연결: 시드 사용자(김정보, `B_DEMO_USER_EMAIL=demo1@specbox.local`)로 앱을 띄워 `/role-b`·`/vault`·공고 상세 200, 샘플 AI 인턴 공고에 지원 등록(303) → 체크리스트 3개 생성: 자격증 `missing`(정보처리기사는 빅데이터분석기사 목록에 없음), 졸업예정증명서 `reissue_needed`(150일 전 발급), 어학 말하기 `retest_needed`(OPIc IM1 < IM2). 알림 4건(재응시·재발급 내일, 마감 D-3·D-1) 예약. DB 행의 `label/origin/optional/evidence`도 채워짐.
- **아직 SPEC과 안 맞는 곳 (다음 작업)**
  1. `excluded` 상태·사용자 항목 추가(`origin='user'`)·`add_user_item`/`exclude_item`·`progress`의 optional 제외가 B 코드에 없다(P0-B1, 화면은 P0-C5). 사용자 조건 수정(`rule` override)은 B 방식으로 따로 있음.
  2. 화면이 `label`·`evidence`·`any_of_names`를 안 보여 준다. 자격증 항목이 "공고에 별도 조건이 없습니다"로 표시돼 오해를 부른다(C5).
  3. 공고 상세에 "원문 공고로 이동"·"공고문 받기"·출처 문구가 없다(버튼은 "채용정보 제공사이트로 이동", C4).
  4. 인증: B는 `B_DEMO_MODE`로 로컬 단일 사용자(`B_DEMO_USER_EMAIL`)만 허용하고 127.0.0.1이 아니면 403. 우리 쿠키 `specbox_user` 방식(C2)과 연결 필요. **AWS(ALB 뒤)에서는 이대로 못 쓴다.**
  5. 큐·설정: B는 별도 `B_SQS_QUEUE_URL`·`B_S3_BUCKET`·리전 기본값 `ap-northeast-2`(랩은 us-east-1)를 쓰고, 작업 종류에 `ingest_postings`·`fail_test`가 없다. `worker/main.py`의 `HANDLERS`에 `process_document`·`send_notifications`도 아직 안 연결했다(P0-B4, P1-B5).
  6. 원본 저장 경로가 `.storage/{user_id}/{doc}.ext`(SPEC은 `.storage/originals/…`, 버킷 `specbox-originals`).
- 가정: B의 보안 설계(원본 다운로드 함수 없음, 키 검증, 업로드 10MB 제한)는 훑어봤고 SPEC 원칙과 같은 방향이라 유지. 코드 전체 감사는 하지 않았다.
- [ ] 캡처: 샘플 공고 상세의 체크리스트(재발급·재응시·미보유 배지), 알림 예정 목록 — 단 C5에서 화면을 고친 뒤 찍는 편이 낫다.

### 트러블슈팅
- `Field 'label' doesn't have a default value` → B의 `INSERT INTO checklist_items`가 새 스키마의 `label`(NOT NULL)을 안 채움 → INSERT 보강.
- `/role-b/vault` 404 → 라우트는 `/vault`(내가 URL을 잘못 침). 

## 2026-12-20 [P0-C2] 데모 사용자 선택(쿠키) + 프로필 편집
- `app/auth.py`: 쿠키 `specbox_user`(= users.id, HttpOnly, SameSite=Lax)로 현재 사용자를 판정. 쿠키가 없거나 없는 사용자면 `/users`로 303. POST는 같은 출처만 허용(쿠키 인증이라 CSRF 방어: `Origin`·`Sec-Fetch-Site` 검사).
- B 화면과 연결: `app/role_b.py`의 `current_user`가 이 쿠키를 쓰도록 바꿨다(함수 이름은 유지 — B 테스트가 `dependency_overrides`로 쓴다). **B의 로컬 전용(127.0.0.1만 허용, `B_DEMO_USER_EMAIL` 단일 사용자) 제한을 제거** — ALB 뒤 AWS에서 쓰려면 필요했다. `B_DEMO_MODE`는 이제 `seed_role_b.py` 가드에서만 쓰인다.
- `app/web.py`: `/users`(사용자 카드 선택), `POST /users/select`·`/users/logout`, `/profile`(조회·저장). `app/profile.py`: 입력 검증 순수 함수(NCS·지역은 `app/codes.py` 코드표에 있는 값만, 학력은 R7050/R7060/R7070, skills는 쉼표·줄바꿈 분리·대소문자 무시 중복 제거·30개/50자 한도). 잘못된 입력은 400으로 폼을 입력값 유지한 채 다시 보여 준다.
- 저장 시 `users` UPDATE를 커밋한 **뒤** `recommend_batch`(해당 user_id)를 발행한다. 로컬(`QUEUE_MODE=local`)에는 상시 Worker가 없어 같은 프로세스에서 `run_local_once()`로 바로 처리 → 저장 직후 추천이 갱신된다(SPEC 3-5). 발행 실패는 저장을 되돌리지 않고 로그만 남긴다(다음 배치가 다시 계산).
- 화면: B의 `base.html`·`theme.css`를 재사용(프로필 메뉴, 사이드바 하단에 현재 사용자·"사용자 전환"). 새 템플릿 `users.html`, `profile.html`.
- 확인 방법: `pytest -q` 69 passed(+프로필 검증 순수 함수, 실제 DB 웹 흐름: 쿠키 없음→/users, 선택→쿠키 Set-Cookie HttpOnly, 저장→DB 반영+추천 행 수=열린 공고 수, 잘못된 입력→400·미저장, 타 출처 POST→403, 없는 사용자 쿠키→303). 서버를 띄워 김정보 선택 후 `/profile`에 NCS R600020, 지역 R3012·R3024, 학력 R7050, skills가 채워지고 `/role-b`·`/vault`가 같은 쿠키로 200.
- 한계(보고서에 명시): 쿠키 값이 users.id 그대로라 누구나 다른 데모 사용자로 바꿀 수 있다. SPEC 결정("로그인 없이 데모 사용자를 고름")에 따른 것이고 가짜 데이터만 있다는 전제다. 실제 서비스라면 서명된 세션·로그인이 필요하다.
- 가정: ① 로그인 직후 이동 경로 `HOME`을 C3 전까지 `/role-b`로 둠(C3에서 `/`로 변경). ② 사용자 학력 선택지에서 R7010(학력무관)은 공고 조건이라 제외, 고졸·전문대졸은 코드를 확인 못 해 없음(화면에 안내문). ③ 지역 목록은 샘플에서 확인된 14개뿐(서울·부산 등 없음).
- [ ] 캡처: `/users` 사용자 선택 화면, `/profile` 화면(저장 후 "저장했어요" 배너)

## 2026-12-20 [P0-C3] `/` 추천 공고 목록
- `GET /`(`app/web.py`, 쿠키 사용자 필수): 해당 사용자의 `recommendations` × 마감 안 지난 `postings`를 점수 높은 순(같으면 마감 빠른 순), 상위 50건. 기관·제목(상세 링크)·점수(0~100, 막대)·D-day(3일 이내 강조)·"왜 추천했나" 칩을 보여 준다. 칩: 내 스킬과 일치한 키워드(진한 색), 희망 직무·지역·학력 충족(회색), 감점 시 "제목에 희망 분야 단서 없음"(주황). 이미 지원 등록한 공고는 "지원 등록됨" 배지. 빈 상태 문구 2종(추천 미계산/공고 없음).
- 변환 로직은 `app/recs.py`의 순수 함수(`dday`, `reason_chips`, `build_cards`)로 분리해 테스트. 로그인 후 이동 경로 `HOME`을 `/`로 변경, 사이드바 첫 메뉴에 "추천 공고" 추가.
- 상세 링크는 C4 전까지 B의 `/role-b/postings/{id}`를 쓴다(C4에서 `/postings/{id}`로 교체).
- 확인 방법: `pytest -q` 75 passed(+`dday`·칩 변환, 실제 DB로 정보통신 공고가 시설미화원 공고보다 HTML에서 앞에 나옴). 시드 데이터로 서버를 띄워 확인한 순서(김정보): AI 인턴 85점 > 우체국금융개발원·국악방송·시설미화원 각 35점. 박경영(경영 희망): AI 인턴 70 > 우체국 55 > 나머지 15.
- 추천 규칙 수정(A5 보완): 화면에서 우체국금융개발원 공고가 감점 없이 55점으로 나온 것을 발견했다. 감점 단서 "개발"이 기관명 "금융**개발**원"에 걸린 오탐이었다 → 단서를 "개발자"로 좁히고 회귀 테스트 추가. 수정 후 35점.
- 한계: 오늘 실제 수집 공고 2건은 제목에 IT 단서가 없어 둘 다 감점된다(우체국금융개발원은 실제로 IT 직무일 수 있다). 감점이 제목·키워드만 보기 때문이며, 임베딩 재순위(P1-A6)가 이를 보완하는 근거다. 데모의 "정보통신 공고가 위"는 `[샘플]` AI 인턴 공고로 보여 준다.
- [ ] 캡처: `/`에서 김정보로 AI 인턴(85점)이 위, 시설미화원(35점, 주황 칩)이 아래인 화면 — SPEC 7절 "시설미화원 공고가 아래로 내려간 화면"

## 2026-12-20 [P0-C4] `/postings/{id}` 공고 상세
- `GET /postings/{id}`(쿠키 사용자 필수, 없는 공고 404): 기관·제목·접수 마감·D-day·내 추천 점수와 근거 칩, 공고 정보(접수 기간·모집 인원·NCS·지역·학력은 코드→이름), 핵심 키워드 칩, **제출서류 후보**(자동 추출 후보임을 밝히고 `evidence` 근거 문장 표시, "공고문을 기준으로 확인하세요" 안내), 응시자격·우대사항·전형방법 **원문(접기)**, 그 밖의 첨부(입사지원서·직무기술서).
- 필수 요소: **"원문 공고로 이동"**(`source_url`), **"공고문 받기"**(`files`의 type A), 하단 **출처 문구** "출처: 공공데이터포털 재정경제부_공공기관 채용정보 조회서비스", **"지원 건으로 등록"**(B의 `POST /role-b/postings/{id}/apply` 재사용; 이미 등록했으면 "제출서류 체크리스트 보기"). 공고문 첨부가 없으면(목록 응답만 있는 공고) 없다고 말하고 원문 링크로 유도한다.
- 링크 보안: 외부 링크는 `http(s)`만 허용(`safe_http_url`, javascript: 등 차단), `target=_blank rel="noopener noreferrer"`. 우대사항은 제목에 "사회형평 가점 대상 등"이라고 밝혀 역량 정보가 아님을 알린다. 샘플 공고는 "응답을 가공한 시연용(마감일 변경)"이라고 하단에 표시.
- 변환은 `app/postings.py` 순수 함수(`file_groups`: 공고문 A가 앞·위험 링크 제외, `names`, `view`). 추천 목록 `/`의 상세 링크를 `/postings/{id}`로 변경.
- 확인 방법: `pytest -q` 80 passed(+링크 안전성·첨부 분류·코드→이름, 실제 DB로 상세 화면의 원문 링크·공고문 받기·출처 문구·등록 버튼·접기 섹션, 404, 등록 후 버튼 전환). 서버(8001)로 확인: 시설미화원(첨부 있음)은 두 버튼 모두, AI 인턴 샘플(첨부 없음)은 공고문 버튼 대신 안내, 수집 공고(우체국금융개발원)는 제출서류 후보 없음 문구와 응시자격 원문.
- 체크리스트는 아직 B 화면(`/role-b/postings/{id}`)에 있다 → P0-C5에서 `/applications/{id}`로 옮긴다.
- [ ] 캡처: 공고 상세 화면 — 원문 링크·공고문 받기·출처 문구가 한 화면에 보이게(시설미화원 샘플 공고 권장)

### 트러블슈팅
- 상세 화면 테스트의 정리(teardown)가 `IntegrityError: checklist_items FK`로 실패하고 테스트 사용자·공고·지원 건이 DB에 남음 → 지원 등록이 만든 `notifications`/`checklist_items`를 먼저 지우도록 픽스처를 고치고, 남은 행은 내 테스트가 만든 id(사용자 2, 지원 건 2, 가상 공고 2)만 골라 삭제. 교훈: FK가 걸린 통합 테스트는 자식 행부터 지운다.
- 8000번 포트를 이미 다른 `uvicorn`이 쓰고 있어(사용자 실행으로 추정) 내 확인용 서버는 8001에서 띄웠고, 내가 띄운 것만 종료했다.
- 데모 데이터 상태: 이전 B 통합 확인 때 김정보가 샘플 AI 인턴 공고에 지원 등록한 상태가 DB에 남아 있다(`applications` 1, `checklist_items` 3, `notifications` 4). 처음 상태로 보려면 `python -m scripts.seed --reset`.

## 2026-12-20 [P0-C5 + P0-B1 보완] `/applications/{id}` 체크리스트와 제외·추가·진행률 (B 대행 — 팀원 이대복에게 알릴 것)
- **B1 로직 보완**(`app/checklist.py`, B 코드 수정): ① `excluded` 상태 — `judge_item`이 제외 항목을 그대로 두고, `reconcile`이 재계산해도 제외를 유지, 제외한 항목의 알림은 취소. ② 사용자 추가 항목(`origin='user'`) — 공고가 바뀌어 `reconcile`이 자동 후보를 정리할 때 지우지 않고 따로 판정(전엔 `used`에 없으면 전부 삭제 → 사용자 항목이 사라질 구조). ③ `progress()` — 분모에서 제외·해당자만(optional)을 뺀다. ④ `build_user_item`/`add_user_item`/`set_excluded`. ⑤ 재계산 때 `label/optional/evidence`도 갱신(수집이 `required_docs`를 덮어쓰므로).
- **화면 통합**: `GET /applications/{id}`(`app/web_apps.py`, `application.html`)가 체크리스트의 유일한 화면. B의 옛 `GET /role-b/postings/{id}`는 지원 건이 있으면 `/applications/{id}`, 없으면 `/postings/{id}`로 303(B의 다른 POST 리다이렉트도 이 경로로 도착). B 템플릿 `posting.html`은 더 이상 쓰이지 않는다(삭제는 B와 상의).
- 화면 요소: 진행률("필수 N개 중 M개 준비됨" — 제외·해당자만 제외), 상태 배지(준비 완료·미보유·재발급 필요·재응시 필요·제외됨)와 "해당자만"·"직접 추가" 표시, 항목 이름·조건 요약(자격증은 "다음 중 하나: …"), **"왜 이 서류가 후보인가요?"로 근거 문장(evidence) 펼치기**, 제외/다시 포함, **빠른 추가**(졸업(예정)·졸업·성적·어학 성적·어학 말하기·자격증·경력증명서/기타), 알림 예정 목록, 안내문 "제출서류는 공고문을 기준으로 확인하세요", 출처 문구. 수정은 진행 중(`active`)인 지원 건에서만. 입력 오류는 화면 위 안내로 보여 준다.
- 보안: 남의 지원 건 조회·수정은 404(`get_owned`), POST는 같은 출처만(쿠키 인증 CSRF 방어), 사용자 행 잠금(`lock_user`) 안에서 변경.
- 확인 방법: `pytest -q` **98 passed**(`B_TEST_MYSQL=1`로 B의 MySQL 통합 테스트 포함, 건너뜀 0). 신규: 진행률·`build_user_item` 거부 케이스·`any_of_names` 판정(순수), 제외→재계산 유지→알림 취소→복원→알림 재생성·사용자 항목 보존·멱등(실제 DB), 화면 렌더링 규칙(공고가 명시한 조건은 수정 불가, 비워 둔 조건만 수정 가능 — B의 옛 화면 테스트를 새 화면으로 이전), **데모 시나리오 4~6단계 흐름(실제 DB·HTTP)**: 지원 등록 → `/applications/{id}` 도착 → 금고에 자격증 업로드하면 "0개 → 1개 준비됨" 자동 재계산 → 항목 추가·중복 거부 안내 → 제외·복원 → 마감 D-3/D-1 알림 → 다른 사용자는 404. 시드 사용자(김정보)의 실제 화면: 미보유(자격증)·재발급 필요(졸업예정, 150일 전 발급)·재응시 필요(OPIc IM1 < IM2) + 알림 4건 + 근거 문장.
- 변경한 B 테스트: `tests/test_role_b_web.py`의 `test_posting_renders_editable_vs_official`은 옛 라우트 렌더링 검사라서 "옛 주소 → 리다이렉트" 검사로 바꾸고, 같은 규칙 검사를 `tests/test_application_page.py`로 옮겼다.
- 가정·한계: ① 사용자 추가 항목의 어학은 조건 없이 "해당 시험 성적이 유효하면 준비됨"(최소 점수 설정은 기존 B의 "내 제출 조건 설정"은 자동 후보 행에만 있고 사용자 항목에는 없음). ② 자격증 사용자 항목은 이름 하나를 `any_of_names`로 저장. ③ `other` 항목의 준비 여부는 사용자가 직접 체크(B 설계 그대로). ④ 시드 AI 인턴 공고의 졸업예정·어학 후보는 손으로 보강한 것(C1 기록 참조).
- [ ] 캡처(SPEC 7절 "웹 화면 4장" 중 체크리스트): 김정보로 `/applications/…` — 진행률, 상태 배지 3종, 근거 펼친 모습, 알림 예정이 한 화면에

### 트러블슈팅
- 새 라우트가 B의 `posting.html` 체크리스트를 복제하는 구조라 B 코드와 화면이 둘이 되는 문제 → B의 옛 상세 라우트를 리다이렉트로 바꿔 화면을 하나로 통일. B의 POST 라우트(조건 수정·상태 변경·재발급 일정)는 그대로 재사용한다.
- 사용자 항목이 `reconcile`에서 지워질 구조였다(`used`에 없는 행 삭제) → 테스트로 먼저 재현 가능한 시나리오(추가 후 2회 재계산)를 만들고 `origin` 기준으로 분리.

## 2026-12-20 [P0-C7] `/health`가 DB까지 확인
- `GET /health`: `SELECT 1`(연결 제한 2초)이 되면 200 `{"status":"ok","db":"ok"}`, 실패하면 **503** `{"status":"unhealthy","db":"down"}`. 예외 문구(호스트명 등)는 응답에 싣지 않고 서버 로그에만 남긴다. ALB 대상 그룹이 DB 장애 인스턴스를 빼게 하려는 것.
- 확인 방법: `pytest -q`(DB 정상 200, 연결 실패 목·쿼리 실패 목은 503이고 응답에 원인 없음). **실제 DB를 내려서 503이 되는 것은 아직 안 봤다** — 로컬 DB를 내리면 사용자가 띄운 서버(8000)까지 영향이 가서 안 했고, AWS에서 RDS 중지/보안그룹 차단으로 확인한다(P0-I5).
- [ ] 캡처(AWS 단계): DB 장애 시 대상 그룹에서 인스턴스가 unhealthy가 된 화면

## 2026-12-20 [P0-B4] Worker에 B 작업 연결, 콘솔 메일 본문 발송 (B 대행 부분)
- `worker/jobs/b_jobs.py`: `send_notifications`(B의 `dispatch_due`), `process_document`(B의 `process_document`), `fail_test`(시연용 일부러 실패)를 Worker 핸들러 형식으로 연결하고 `worker/main.py`의 `HANDLERS`에 등록. 실패는 삼키지 않는다(메시지는 큐에 남음 → SQS에서는 재시도·DLQ). B의 `parse_job`은 `ingest_postings`·`fail_test`를 모르므로 B 자체 SQS 폴러(`role_b_sqs.py`)는 쓰지 않고 우리 Worker 한 곳에서 처리한다.
- `worker/notify.py`(B 코드 수정): 콘솔 발송이 한 줄이 아니라 메일 본문 형태(받는 사람 이름·제목·공고·마감·확인 링크·"공고문을 기준으로 확인하세요")를 출력한다. 받는 사람 이메일은 출력하지 않는다. `dispatch_due`에 `application_id` 옵션 추가(그 지원 건 알림만 발송).
- **테스트가 데모 알림을 소진할 뻔한 문제**: `dispatch_due(force=True)`는 오늘 보낼 알림 전부를 발송 처리하므로, 내일(12/21) 데모 알림이 예약된 상태에서 테스트를 돌리면 SNS 메일 캡처용 알림이 "발송 완료"가 된다. 오늘은 날짜가 달라 무사했음을 확인(발송 0건/총 4건). `application_id`로 제한하고, "다른 지원 건 알림은 건드리지 않는다" 테스트를 추가했다.
- 확인 방법: `pytest -q` 105 passed(+`B_TEST_MYSQL=1` 107 passed): 큐에 `send_notifications` → `worker.main --once` → 콘솔 메일 본문 출력·`sent_at` 기록, 같은 발송 2회에도 메일 1건(멱등), `process_document` 처리, `fail_test`는 예외·큐에 남음, 알 수 없는 작업 거부.
- 한계: SNS 발송 경로(`NOTIFY_MODE=sns`)는 B 코드가 `B_SNS_TOPIC_ARN`·`B_ALLOW_DEMO_SNS=1`·리전 기본값 `ap-northeast-2`를 요구한다. 랩(us-east-1)·우리 설정 이름으로 맞추는 건 P1-I11에서. 09:00 KST 이전에는 발송하지 않는 제한(`dispatch_due`)은 유지(시연은 `force`).
- 사람이 할 일(캡처): **내일 12/21 09:00 KST 이후**에 데모 알림 2건(재응시·재발급)이 보내진다. 그 전에 `pytest`를 돌려도 이제는 소진되지 않는다. 캡처 절차: `python -c "from common.jobs_queue import send_job; send_job('send_notifications', {})"` → `python -m worker.main --once`로 콘솔 메일 본문 출력 화면. 이후 `/role-b/notifications`에서 "발송 완료"로 바뀐 화면.
- [ ] 캡처: 콘솔 메일 본문 출력, 알림 목록의 "발송 완료" 전환

## 2026-12-20 [인프라 가드] AWS 계정 안전장치 (P0-I1 준비)
- 규칙(CLAUDE.md 4절 추가): AWS 명령은 `AWS_PROFILE=specbox`로만 실행한다. `default` 프로필은 사용자의 개인 계정이라 절대 쓰지 않는다. 모든 `infra/` 스크립트는 시작 시 `voclabs` 역할인지 확인하고 아니면 종료한다.
- `infra/common.sh`: 모든 `infra/*.sh`가 맨 위에서 `source`한다. ① `AWS_PROFILE`이 있는데 `specbox`가 아니면 AWS를 호출하기 전에 종료, 아니면 `specbox`로 고정 ② 환경변수 자격증명(`AWS_ACCESS_KEY_ID` 등)은 프로필보다 우선하므로 지운다(개인 계정 키가 환경에 남아 있어도 안 쓰이게) ③ 리전 `us-east-1` 고정 ④ `aws sts get-caller-identity`의 ARN이 `assumed-role/voclabs`가 아니면 종료(`❌ 랩 계정 아님`), 자격증명 확인 자체가 실패해도 종료. `infra/whoami.sh`: 가드만 통과시켜 보는 읽기 전용 확인(계정 번호·세션 이름은 출력하지 않음). `infra/state.env`를 `.gitignore`에 추가.
- 확인 방법: `tests/test_infra_guard.py` 6개(가짜 `aws`로 AWS 호출 없이): 랩 계정 통과·프로필 specbox·환경변수 키 제거, 개인 ARN 거부, `default`/다른 프로필은 aws를 한 번도 부르기 전에 거부, 자격증명 실패 시 종료, whoami의 마스킹, **`infra/`의 모든 스크립트가 첫 명령으로 가드를 source하는지 검사**(새 스크립트가 빠뜨리면 테스트 실패). 실제 랩 프로필로 `AWS_PROFILE=specbox bash infra/whoami.sh` → `✅ 랩 계정 확인됨`.
- 앞으로 내가 AWS 명령을 직접 실행할 때도 항상 `AWS_PROFILE=specbox`를 붙인다.

## 2026-12-20 [P0-I1] 네트워크 스크립트 작성 (아직 실행 전)
- `infra/up-network.sh`(VPC 3·서브넷 8·IGW·라우트 테이블 4·Peering 2·경로·보안 그룹 6), `up-nat.sh`/`down-nat.sh`(NAT는 시간당 과금이라 분리), `lib.sh`(공용 함수). 리소스는 `Name`·`Project=specbox` 태그로 찾아서 이미 있으면 건너뛰고, ID는 `infra/state.env`에 기록. `--dry-run`은 조회만, `--verify`는 설계 점검(비전이·무 NAT·sg-rds에 collector 없음).
- 설계 판단: ① Peering은 Service–Data, Processing–Data 둘뿐, `rt-proc`/`rt-data`에 `0.0.0.0/0` 없음(Processing 무 NAT). ② `sg-rds`는 피어 보안 그룹 참조(web·worker)로 연다. 이게 안 되면 서브넷 CIDR로 열 수 있지만 수집기까지 닿게 돼 설계가 약해지므로 `--sg-cidr-fallback`을 **명시했을 때만** 쓴다(쓰면 보고서에 기록).
- 확인: `--dry-run`이 8개 서브넷·경로·SG 규칙까지 계획을 출력(전부 신규). 가드 테스트 통과(lib.sh도 첫 줄에서 가드 source).

## 2026-12-20 [P0-I1] 네트워크 실제 생성 (랩 계정)
- `AWS_PROFILE=specbox bash infra/up-network.sh`로 VPC 3·서브넷 8·IGW·라우트 테이블 4·Peering 2(수락·active)·경로 5·보안 그룹 6을 생성. 첫 실행에 오류 없이 끝났고 `--verify` 점검 15개 전부 통과: Processing·Data 라우트 테이블에 `0.0.0.0/0` 없음, Service 라우트 테이블에 Processing 경로 없음(비전이 Peering), `sg-rds`는 `sg-web`·`sg-worker`만 허용하고 `sg-collector`는 없음.
- **피어 보안 그룹 참조(`sg-rds` ← 다른 VPC의 `sg-web`/`sg-worker`)가 랩에서 됐다.** CIDR 후퇴안(`--sg-cidr-fallback`)은 쓰지 않았다 → 수집기 DB 차단 설계가 보안 그룹 수준으로 유지된다. 보고서의 "수집기는 DB에 닿을 수 없다" 근거.
- 확인 방법: 두 번째 실행에서 새로 만든 것 0개, "이미 있음" 44줄(멱등), 같은 점검 통과 → `docs/evidence/logs/P0-I1_second_run.txt`. 리소스 ID는 `infra/state.env`(git 제외, 24줄).
- 과금: 이번 단계 리소스는 시간당 과금 없음(NAT 미생성). 
- [ ] 캡처: 콘솔 VPC → 피어링 연결 2개(활성), 서브넷 목록, `specbox-sg-rds` 인바운드 규칙(소스가 sg-web·sg-worker인 화면), `specbox-rt-proc` 라우트(10.30.0.0/16만)

## 2026-12-20 [P0-I2] 저장소·큐 생성 (랩 계정)
- `infra/up-storage.sh`: S3 버킷 3(`specbox-originals/postings/logs-<무작위 8자>`, 퍼블릭 차단 4종, SSE-S3), S3 Gateway Endpoint 2(Service는 `rt-svc-private`, Processing은 `rt-proc`에 연결), 원본 버킷 정책(SPEC 5-4: `GetObject`는 Processing vpce 외 거부, `PutObject`는 Service vpce 외 거부), SQS `specbox-jobs`(가시성 300초, DLQ 최대 수신 3, SSE-SQS)와 `specbox-jobs-dlq`(보관 14일), SQS Interface Endpoint(Processing 서브넷 a·b, `sg-endpoint`, Private DNS). 정책 템플릿은 `infra/policies/originals-bucket.json.tmpl`(`tests/test_infra_policies.py`가 검사).
- 버킷 접미사는 계정 번호 대신 무작위 값을 `infra/state.env`에 저장해 재사용(계정 번호가 로그·문서에 안 나옴). 정책은 두 엔드포인트가 모두 만들어진 **뒤에만** 적용(정책이 먼저 걸려 잠기는 순서 문제 방지).
- 확인 방법: 첫 실행 후 점검 9개 통과. 그중 **VPC 밖(내 컴퓨터)에서 원본 버킷에 PUT → AccessDenied**(정책이 실제로 동작하는 증거), 공고 버킷 쓰기·삭제는 정상. 두 번째 실행은 새로 만든 것 0개(멱등) → `docs/evidence/logs/P0-I2_second_run.txt`.
- **아직 확인 못 한 것**: "Processing EC2에서 NAT 없이 `aws sqs receive-message` 성공"(SQS Interface Endpoint가 실제로 쓰이는지)과 "Service 엔드포인트로 업로드 성공 / Web에서 원본 GET은 AccessDenied". EC2가 있어야 해서 P0-I5·I6·I8(`verify.sh`)에서 확인한다. 엔드포인트가 `available`인 것까지만 확인됨.
- 과금 주의: **SQS Interface Endpoint는 시간당 과금**(서브넷 2개 = ENI 2개). 안 쓸 때 `infra/down-endpoints.sh`(나중에 `down.sh`에 포함).
- 가정/한계: S3 Gateway Endpoint는 Service 쪽에 `rt-svc-private`만 연결했다(SPEC 표 기준). 수집기가 public 서브넷에 있으면 S3에는 IGW 경로로 가고 postings 버킷에는 정책이 없어 동작은 한다.
- [ ] 캡처: 콘솔 S3 → 원본 버킷 권한 탭의 버킷 정책(두 Deny), 퍼블릭 액세스 차단 "켬"; VPC → 엔드포인트 목록(S3 Gateway 2·SQS Interface 1); SQS → `specbox-jobs`의 DLQ 설정(최대 수신 3); **원본 버킷을 콘솔에서 열려고 할 때 나오는 접근 거부**(정책이 걸린 지금 찍을 것)

## 2026-12-20 [P0-I3] RDS MySQL 생성 (랩 계정)
- `infra/up-rds.sh`: DB 서브넷 그룹(Data a·b), RDS `specbox-db`(MySQL 8.0, `db.t3.micro`, 20GB gp3, 단일 AZ, 퍼블릭 접근 불가, `sg-rds`), 마스터 비밀번호는 무작위 32자를 만들어 SSM SecureString `/specbox/db_password`에만 저장(출력·로그·명령행 인자에 노출 없음: 권한 600 임시 파일로 전달 후 삭제), 접속 주소는 비밀이 아니라 SSM `/specbox/db_host`(String)에 기록. 중지 상태면 시작하고, 이미 있으면 건너뛴다. 비밀번호만 없는 경우에는 자동으로 바꾸지 않고 멈춘다.
- **랩에서 SSM Parameter Store(SecureString)가 됐다.** 따라서 비밀값을 `.env` 없이 SSM에서 읽는 CLAUDE.md 3절 방침이 그대로 가능하다.
- 확인 방법: 첫 실행에 오류 없이 available까지 갔고 점검 8개 통과(엔진·클래스·단일 AZ·비공개·`sg-rds`·Data VPC·SSM 2개). 두 번째 실행은 새로 만든 것 0개(멱등) → `docs/evidence/logs/P0-I3_second_run.txt`.
- **아직 안 된 것**: SPEC 완료 기준 "Web에서 접속, 테이블 7개". RDS가 비공개(Data VPC, Peering은 `sg-web`·`sg-worker`만 허용)라서 이 컴퓨터에서는 접속되지 않는다(설계 의도). 스키마는 Web/Worker 인스턴스(P0-I5·I6) 부팅 때 `python -m scripts.apply_schema`로 적용한다. 이 스크립트는 테이블이 있으면 건너뛰어 다시 실행해도 안전하다(`db/schema.sql`은 수정하지 않음).
- 선택·가정: 백업 보존 0일(랩 비용·단순함, 보고서에 한계로 명시), 저장 암호화는 안 켬(SPEC에 없음, P1-I13 KMS 시도 때 같이 판단), 엔진 마이너 버전은 AWS 기본값.
- 과금 주의: **RDS는 시간당 과금.** 안 쓸 때 `bash infra/down-rds.sh`(중지, 삭제 아님). 중지해도 7일 뒤 자동 재시작된다.
- [ ] 캡처: 콘솔 RDS → `specbox-db` 요약(엔진·클래스·단일 AZ·퍼블릭 액세스 "아니요"), 연결 및 보안 탭(보안 그룹 `specbox-sg-rds`, 서브넷 그룹), Systems Manager → 파라미터 스토어의 `/specbox/db_password`가 SecureString으로 보이는 화면(값은 열지 말 것)

## 2026-12-20 [P0-I4][P0-I5] Web 배포 (ALB + ASG) — NAT 생성 포함
- **I4 배포 방식**: `infra/deploy.sh`가 `git ls-files`(추적 파일 + ignore 안 된 새 파일)로 앱을 묶어 `specbox-postings` 버킷 `deploy/specbox.tar.gz`에 올리고, Web ASG가 있으면 인스턴스 새로 고침(최소 50% 유지)을 시작한다. `.env`·`.storage`·`.venv`·`state.env`는 목록에 못 들어가고, 비밀 파일 이름 패턴이 보이면 중단한다(96개 파일, 116KB). 재배포는 `bash infra/deploy.sh` 한 줄.
- **I5 구성**: `infra/up-web.sh` — 대상 그룹(HTTP 8000, 헬스체크 `/health`, 15초 간격·정상 2·비정상 2) + ALB(인터넷 연결, 80, svc-public-a·b, `sg-alb`) + 시작 템플릿(AL2023, t3.micro, `sg-web`, `LabInstanceProfile`, IMDSv2 필수) + ASG(최소·희망 2, 최대 4, svc-private-a·b, ELB 헬스체크, 유예 300초). user-data(`infra/user-data-web.sh.tmpl`)에는 비밀값이 없다: 부팅 때 SSM에서 DB 주소·비밀번호를 읽어 `/etc/specbox/web.env`(권한 600)에 쓰고, systemd가 스키마 적용(`scripts.apply_schema`, 실패 시 15초 뒤 재시도) → uvicorn 순서로 띄운다. B 코드가 따로 읽는 `B_S3_BUCKET`·`B_SQS_QUEUE_URL`·`B_DOCUMENT_JOB_MODE=sqs`와 리전(`us-east-1`; B 기본값은 ap-northeast-2)을 명시했다.
- **NAT 필요**: Web이 Service private에 있어 `dnf`/`pip`이 NAT를 거친다 → `infra/up-nat.sh` 실행(처음 써 봤고 한 번에 성공). **NAT·ALB·EC2 2대는 시간당 과금** → 하루 끝에 `bash infra/down-web.sh` + `bash infra/down-nat.sh`.
- 확인: 첫 실행에 오류 없이 healthy 2개, 점검 6개 통과(ALB `/health` 200 + `"db":"ok"`, `/users` 200, Web에 공인 IP 없음) → `docs/evidence/logs/P0-I5_first_run.txt`. **"테이블 7개"(I3 완료 기준)**: `/users`가 `users` 테이블을 조회해 200이 나오고 `/health`가 DB에 `SELECT 1`을 하므로 스키마가 적용된 것은 확인됨. 7개 전체 수는 아직 직접 세어 보지 않았다(Web에서 `apply_schema` 출력 로그 필요).
- **인스턴스 1대 종료 시험**(`infra/test-asg-recovery.sh`, `docs/evidence/logs/P0-I5_asg_recovery.txt`): 20:36 종료 → healthy 2→1, ASG가 새 인스턴스를 띄워 약 3분 15초 뒤 healthy 2 복구. 그동안 ALB `/health` 응답 **25회 중 24회 200, 1회는 200이 아님**(어떤 코드인지는 기록하지 않았다. 종료된 대상이 헬스체크로 빠지기 전의 짧은 구간으로 추정되나 확인한 것은 아님). 즉 "응답 유지"는 거의 맞지만 완전 무중단은 아니다 — 보고서에는 그대로 쓴다.
- 한계/가정: ① ALB는 HTTP 80만(HTTPS 없음, 랩 제약·시간). 쿠키 인증이 평문으로 오가며 데모 데이터는 가짜뿐이다. ② Web은 `QUEUE_MODE=sqs`로 작업을 큐에 넣지만 **Worker가 아직 없어서(P0-I6) 추천 재계산·서류 처리 작업은 쌓이기만 한다**. ③ 데모 사용자·공고는 아직 RDS에 없다(`scripts.seed`는 DB에 닿는 인스턴스에서 실행해야 함) → I6·I8 이후 처리. ④ 앱 경로 `/applications`, `/vault` 등 로그인 필요 화면은 시드 전이라 확인 못 함.
- [ ] 캡처: 콘솔 EC2 → 대상 그룹 `specbox-web-tg`의 healthy 2개 화면, ALB 주소로 접속한 앱 화면(주소창 포함), ASG 활동 기록(인스턴스 종료→새 인스턴스 시작), 종료 시험 직후 대상 그룹이 1개로 줄었다가 2개로 복구되는 화면(다시 찍으려면 `bash infra/test-asg-recovery.sh`)

## 2026-12-20 [P0-I6] Worker (SQS 폴링 + AMI + ASG)
- **코드**: `worker/sqs_loop.py`(`python -m worker.main --poll`). 처리에 성공한 메시지만 삭제, 실패는 삭제하지 않아 SQS가 재전달하고 3회 초과 시 DLQ로 옮긴다(예외를 삼켜 성공 처리하지 않음). 실패 메시지는 가시성 타임아웃을 10초로 줄여 재시도·DLQ 시연이 몇 분 안에 끝나게 했다(큐 기본값 300초면 약 10분). 메시지마다 DB 연결을 새로 연다(상주 프로세스의 끊긴 연결 방지), SIGTERM이면 처리 중인 메시지를 끝낸 뒤 종료, 로그에는 job_type·결과·수신 횟수만 남기고 payload는 찍지 않는다. `tests/test_sqs_loop.py` 5개(가짜 SQS).
- **인프라**: `infra/up-worker.sh` — SSM Interface Endpoint(Processing) + Worker AMI + 시작 템플릿(t3.micro, `sg-worker`, IMDSv2, 공인 IP 없음) + ASG(최소 1·최대 3, proc-private-a·b). AMI는 Service private의 임시 인스턴스(NAT 사용)에서 패키지만 설치하고 스스로 멈춘 뒤 이미지를 만들고 임시 인스턴스를 종료한다(실패해도 종료하도록 trap). **앱 코드는 AMI에 굽지 않고 부팅 때 S3에서 받는다** → 코드 수정은 `bash infra/deploy.sh`(Web·Worker ASG 인스턴스 새로 고침)만으로 반영, 패키지가 바뀔 때만 `up-worker.sh --rebake`.
- **설계 판단(SPEC에 없던 것)**: Processing에는 NAT가 없어 Worker가 SSM에서 DB 비밀번호를 읽을 수 없다. 비밀번호를 user-data·AMI에 넣으면 시작 템플릿·이미지에 비밀값이 남아 CLAUDE.md 3절에 어긋나므로, **SSM Interface Endpoint를 Processing에 추가**했다(근거는 SPEC 5-3 표에 한 줄 추가). 비용: Interface Endpoint 시간당 과금 1개 추가 → `down-endpoints.sh`가 SQS·SSM 둘 다 지운다.
- 확인 방법(`infra/test-worker-dlq.sh`, 로그 `docs/evidence/logs/P0-I6_worker_test.txt`): ① 성공 경로 — `recommend_batch`를 큐에 넣으면 **6초 만에 큐에서 사라짐**(Worker가 SQS Interface Endpoint로 받아 DB에 접속해 처리해야만 삭제되므로, Processing에서 NAT 없이 SQS 수신이 되고 Peering 경유 DB 접속이 되는 증거 → I2의 "Processing에서 NAT 없이 SQS 수신" 미확인 항목 해결). ② 실패 경로 — `fail_test`가 **약 74초 만에 DLQ로 이동**(P1-B6 시연 재료). 시작 때 두 큐가 비어 있는지 확인하고, 끝나면 DLQ에서 이 시험 메시지만 골라 지웠다(다른 메시지가 있으면 중단).
- 한계: Worker 로그를 직접 보지는 못했다(Processing에는 SSH·SSM 세션·CloudWatch Logs 경로가 없음 — 필요하면 ssmmessages·ec2messages·logs 엔드포인트를 더 달아야 하는데 비용 대비 근거가 약해 안 함). "Worker 로그에 메시지 처리 기록"은 위 큐·DLQ 동작으로 대체 증거를 삼았다. 필요하면 `aws ec2 get-console-output`으로 부팅 로그만 볼 수 있다. 수집기(P0-I7)가 없어 `ingest_postings`는 아직 AWS에서 시험하지 않았다.
- [ ] 캡처: 콘솔 EC2 → Worker 인스턴스(Processing 서브넷, 공인 IPv4 없음), Auto Scaling 그룹 `specbox-worker-asg`(최소 1/최대 3), VPC → 엔드포인트 목록(SQS·SSM Interface), SQS → `specbox-jobs-dlq`에 `fail_test`가 도착한 화면(`bash infra/test-worker-dlq.sh --keep`으로 지우지 않고 남겨 찍는다), 시험 스크립트 실행 출력

## 2026-12-20 [P0-I7] 수집기 EC2 (ASG 1/1/1 + systemd 타이머)
- `infra/up-collector.sh`: Service private의 수집기 1대(ASG 1/1/1: 죽으면 복구, `deploy.sh`로 코드 새로 고침 가능), `sg-collector`(인바운드 없음), 매일 `23:30 UTC`(= 08:30 KST) systemd 타이머가 `python -m collector.fetch` 실행. **환경 파일에 `DB_*`가 없다**(수집기는 DB 접근 불가가 설계; `sg-rds`에도 `sg-collector`가 없음). `collector/`·`common/`에 DB import가 없는 것도 확인.
- **설계 판단**: ① SPEC은 "EC2 1대 + cron"인데 ASG(1/1/1) + systemd 타이머로 했다(자가 복구·코드 갱신 경로를 Web·Worker와 같게 하려고; cron보다 로그가 journald에 남음). ② **API 키는 디스크·user-data에 쓰지 않는다**: 실행할 때마다 SSM(`/specbox/data_go_kr_key`)에서 읽어 프로세스 환경변수로만 쓴다 → 키를 나중에 넣어도 재부팅 불필요. 키는 사람이 `bash infra/put-api-key.sh`(입력 숨김)로 넣는다(내가 `.env`를 읽을 수 없어서이기도 함).
- 확인: 점검 6개 통과(공인 IP 없음, 보안 그룹은 `sg-collector` 하나, 타이머 enabled·active, 다음 실행 23:30 UTC, `DB_*` 없음) → `docs/evidence/logs/P0-I7_first_run.txt`. **아직 안 된 것**: API 키가 SSM에 없어 AWS에서의 실제 수집(`list_calls`·`detail_calls` 로그, `ingest_postings` → DB 반영)은 못 해 봤다 → 사람이 키를 넣은 뒤 아래 "다음 확인" 참고.
- 다음 확인: `bash infra/put-api-key.sh` 후 `bash infra/run-on.sh specbox-collector 'sudo systemctl start specbox-collector.service; sleep 20; journalctl -u specbox-collector --no-pager -n 15'`.
- [ ] 캡처: EC2에서 수집기 인스턴스 요약(프라이빗 IP만, 공인 IP 없음), 수집기 보안 그룹 인바운드 규칙 "없음", `sg-rds` 인바운드에 `sg-collector`가 없는 화면

## 2026-12-20 [P0-I8] 침해 가정 테스트 (`infra/verify.sh`) — 7개 항목 전부 통과
- `bash infra/verify.sh` → `docs/evidence/logs/verify.txt`(PASS 7 / FAIL 0). 대조군을 같이 둬서 "왜 막혔는지"가 보이게 했다.
  1. 웹이 털림: Web 인스턴스에서 원본 버킷에 **PUT 성공**, 같은 객체 **GET은 AccessDenied**("explicit deny in a resource-based policy" 문구 포함).
  2. 수집기가 털림: 같은 RDS:3306 접속이 Web(대조군)은 `rc=0`(열림), 수집기는 `rc=124`(타임아웃) → `sg-rds`가 `sg-collector`를 허용하지 않아서.
  3. 처리 서버가 털림: 프로브에서 `https://example.com` 실패(`exit=28` 타임아웃), 같은 명령이 Web(대조군)에서는 `200`.
  4. 웹→처리 서버 이동: 시험 동안만 `sg-worker`에 ICMP(10.10.0.0/16)를 열어 SG를 통과시키는 상태로 ping → **100% 손실**. Service 라우트 테이블에 10.20.0.0/16이 없어서(경로 부재). 시험 후 규칙을 닫고 `sg-worker` 인바운드 0개 복구를 확인(`trap`으로 실패해도 닫음).
  5. 정상 경로: 프로브에서 Web이 올린 원본 **GET 성공**, **PUT은 AccessDenied**(Processing은 읽기 전용), SQS 호출 성공(NAT 없이 Interface Endpoint).
- **한계(보고서에 그대로)**: Worker 인스턴스에는 명령을 보낼 수 없다(Processing에 `ec2messages`/`ssmmessages` 엔드포인트가 없어 SSM Run Command가 전달 안 됨 — 시험해 보니 Pending에서 멈춰 명령을 취소함). 그래서 3·5번은 **Worker와 같은 서브넷·`sg-worker`·`LabInstanceProfile`·엔드포인트를 쓰는 임시 프로브 인스턴스**에서 측정했다(Worker 자체가 아님). 프로브는 시험 후 종료하고 시험 객체도 지운다. Worker 자체의 동작은 I6의 큐 처리·DLQ 시험으로 별도 확인.
### 트러블슈팅
- 에러: 첫 실행에서 1번이 FAIL → 원인: 읽기는 실제로 막혔는데(403 Forbidden) `aws s3 cp`가 먼저 `HeadObject`를 불러 "AccessDenied" 문구 대신 "Forbidden"이 나와 내 검사 문구와 안 맞았다 → 해결: `aws s3api get-object`로 바꿔 실제 "AccessDenied" 메시지를 증거로 남김.
- 에러: 증거 로그에 **AWS 계정 번호(12자리)** 가 찍힘(프로브 PUT 거부 메시지의 역할 ARN) → 해결: 커밋 전에 로그를 가렸고, `verify.sh` 출력 전체에서 12자리 숫자를 `<account>`로 치환하도록 수정. 이후 로그에 잔존 0건 확인.
- [ ] 캡처: `bash infra/verify.sh` 실행 화면(터미널 전체), 콘솔에서 원본 버킷 정책 두 Deny, Web 인스턴스에서의 AccessDenied 장면은 로그로 대체 가능

## 2026-12-20 [P0-I8 보충] AWS 데모 데이터(시드)와 e2e
- Web 인스턴스에서 `scripts.seed` 실행(SSM Run Command, DB 비밀번호는 환경 파일에서 프로세스로만 전달): 사용자 2·샘플 공고 2·가짜 서류·지원 건. AWS RDS에서의 추천 점수가 로컬과 같다(김정보 0.85/0.35, 박경영 0.70/0.15) → `docs/evidence/logs/P0-I8_aws_seed.txt`.
- `bash infra/e2e.sh`(→ `scripts/e2e_aws.py`): ALB 주소로 `/health`(DB 확인) → 사용자 선택 → 추천 목록(점수 85·35) → 공고 상세(출처·원문 링크) → 지원 등록 → 체크리스트 → **서류 업로드(Web→S3 PUT)** → 큐가 비고 DLQ 0건 → 시험 서류 삭제. 통과 → `docs/evidence/logs/P0-I8_e2e.txt`.
- **"Worker가 처리했다"는 증거의 약점과 보강**: e2e에서 5초 뒤 큐가 비어 있었다는 사실만으로는 "처리되어 비었다"와 "애초에 안 들어갔다"를 구분할 수 없었다. CloudWatch 지표로 21:10에 `NumberOfMessagesSent=1`·`NumberOfMessagesDeleted=1`을 확인했다(Worker는 성공해야만 삭제하므로, 업로드 → 큐 → Worker의 S3 읽기 → 삭제가 실제로 일어난 증거). 로그 파일 끝에 덧붙임.
- 한계: 업로드 후 체크리스트 진행률이 "필수 3개 중 0개"로 안 바뀌었다 — 시험 서류가 공고의 필수 항목(재응시·재발급 대상 등)에 맞지 않는 종류라서이고, 로컬 흐름 테스트(`tests/test_application_flow.py`)에서는 재계산이 확인된다. AWS에서 진행률 변화를 보여야 하면 공고 항목에 맞는 서류(예: AI 인턴의 졸업증명서)로 시연한다.
- [ ] 캡처: ALB 주소로 접속한 추천 목록(점수·근거 칩), 공고 상세(출처·원문 링크), 체크리스트 화면, 서류 금고 화면. (e2e 시험 서류는 이미 지워져 금고에 남지 않음)

## 2026-12-20 [P0-I9] 비용 정리·복원 스크립트 (작성 + dry-run까지, 실제 내림→복원은 미실행)
- `infra/down.sh`: Web·Worker·수집기 ASG를 0으로, ALB 삭제, Interface Endpoint(SQS·SSM) 삭제, 인스턴스가 종료되기를 기다린 뒤 NAT·Elastic IP 삭제, RDS 중지. **남기는 것**: RDS 데이터(중지), S3, SQS 정의, AMI, 시작 템플릿, ASG 정의, VPC·Peering·SG. `infra/up.sh`: 네트워크 → 저장소·큐 → RDS 시작 → NAT → 코드 묶음 → Web → Worker → 수집기 순으로 복원(이미 있는 것은 건너뜀). ALB를 새로 만들면 **접속 주소가 바뀐다**(끝에 출력) — 그래서 Web 다음에 Worker·수집기를 올려 새 주소가 시작 템플릿 user-data에 반영되게 했다.
- **고친 것(설계 점검 중 발견)**: `up-worker.sh`·`up-collector.sh`는 ASG가 이미 있으면 크기를 건드리지 않아서, `down.sh`로 0으로 줄인 뒤 `up.sh`를 해도 Worker·수집기가 돌아오지 않는 구멍이 있었다 → Worker는 희망 수가 0일 때만 1로 되살리고(1 이상이면 이후 스케일링을 존중), 수집기는 1/1/1로 맞추도록 수정.
- 확인: `down.sh --dry-run`, `up.sh --dry-run`이 현재 상태에서 의도한 계획을 출력(전부 "이미 있음"/삭제 예정). 가드 테스트 통과.
- **실행 못 한 것**: 실제로 `down.sh` → `up.sh`를 돌려 복원되는지는 시험하지 못했다. 자동 모드 검사기가 `down.sh` 실행을 파괴적 동작으로 막았고(EC2·ALB·NAT·엔드포인트 삭제, RDS 중지), 우회하지 않고 사용자 판단에 맡겼다. 복원 경로가 시험되지 않았다는 점이 위험이므로, 캡처를 마친 뒤 사람이 직접 `bash infra/down.sh && bash infra/up.sh` 한 사이클을 돌려 확인하는 것을 권한다(약 30~40분, 끝나면 `bash infra/e2e.sh`·`bash infra/verify.sh`로 재검증).
- 과금 현황(지금 켜져 있는 것): NAT, ALB, EC2(Web 2·Worker 1·수집기 1), Interface Endpoint 2개(SQS·SSM), RDS. 하루 끝에 `bash infra/down.sh`.
- [ ] 캡처: (down 실행 후) EC2 목록이 비고 ALB·NAT·엔드포인트가 사라진 화면, RDS "중지됨" 상태 — "비용 관리" 절의 재료

## 2026-12-21 [P0-I9 검증] down.sh → up.sh 실제 사이클, 랩 중단 사고와 대응
- **사이클 결과**: `bash infra/down.sh`(05:32~05:39, 7분) → EC2·NAT·ALB·Interface Endpoint·EIP 0, RDS 중지 → `bash infra/up.sh`(05:39~) 로 복원. 복원 후 `e2e.sh`(통과)·`verify.sh`(PASS 7/FAIL 0)·`test-worker-dlq.sh`(성공·DLQ 경로 통과) 재실행. 로그: `docs/evidence/logs/P0-I9_down.txt`, `P0-I9_up.txt`, 복원 후 `P0-I8_e2e.txt`·`verify.txt`·`P0-I6_worker_test_after_cycle.txt`, 복원 전 기록은 `*_before_cycle.txt`로 보존. **ALB를 새로 만들어 접속 주소가 바뀐다**(`up.sh` 끝에 출력, 이 시점 `http://specbox-alb-1706348526.us-east-1.elb.amazonaws.com`). RDS 데이터(시드 사용자·공고)는 중지·재시작 후에도 그대로 남았다.
### 트러블슈팅 (보고서 재료)
- **랩 세션 만료로 자격증명 무효**: `down.sh`가 가드에서 멈춤(`ExpiredToken`), 아무것도 삭제되지 않았고 리소스는 계속 켜져 있었다. 사람이 랩을 다시 시작하고 `[specbox]` 프로필을 갱신해야 했다(첫 갱신은 반영 안 돼 한 번 더 필요했음).
- **랩이 멈춘 동안 교체된 Worker·수집기가 조용히 죽어 있었다**: 23:18 KST(랩 세션 종료)에 ASG가 두 인스턴스를 교체했는데, 새 인스턴스는 인스턴스 역할 자격증명이 무효한 구간에 떠서 부팅 스크립트의 `aws s3 cp`가 403(HeadObject Forbidden)으로 6번 실패하고 종료했다(Worker 콘솔: `SSM Agent unable to acquire credentials`). Worker·수집기 ASG는 EC2 상태만 보므로 앱이 없어도 "정상"으로 남았다. Web은 ELB 헬스체크가 있어 05:11 KST에 스스로 교체돼 회복했다. **대응**: ① Worker·수집기 부팅 스크립트에 `trap ERR → shutdown -h now`를 넣어, 부팅이 실패하면 인스턴스를 멈춰 ASG가 새로 띄우게 함(랩이 복구될 때까지 교체를 반복하다 회복) ② `up-worker.sh --verify`에 "최근 6분 큐 수신 지표가 있는가" 점검 추가(인스턴스 running만 보던 점검은 이 실패를 놓쳤다) ③ 코드 묶음(S3 객체)은 무사했음을 확인.
- **내 시험 스크립트의 오탐**: `test-worker-dlq.sh`가 큐 메시지 수가 한 번 0으로 보이면 "처리됨"으로 판정했는데, SQS 근사 메시지 수는 전송 직후 몇 초간 0으로 보일 수 있다. Worker가 죽어 있는 상태에서도 "성공"이 나왔다(CloudWatch 지표로 발견: 전송 2·수신 0). **대응**: 큐가 30초 연속 0이어야 통과(`test-worker-dlq.sh`, `e2e.sh`). 앞선 I6·e2e 증거는 지표에서 전송·삭제 건수가 일치해 유효함을 따로 확인했다.
- **`up.sh`가 `down.sh` 직후 실패할 뻔함**: RDS가 `stopping`일 때 `up-rds.sh`는 `stopped`일 때만 시작하고 그 외에는 `available`을 기다리기만 해서 15분 뒤 실패했을 것 → 중지가 끝날 때까지 기다린 뒤 시작하도록 수정(사이클 시험 전에 코드를 읽다 발견).
- **`up-worker.sh --verify`가 부팅 직후에 실패**(Worker는 정상): 새로 넣은 수신 지표 점검이 인스턴스 부팅·지표 지연보다 먼저 실행됨 → 수신 활동이 보일 때까지(최대 10분) 기다린 뒤 판정하도록 수정.
- 사이클 중 남은 시험 메시지: 위 오탐 시험이 큐에 `fail_test`를 남겨 새 Worker가 DLQ로 보냈다 → 내용(`job_type=fail_test`)을 확인하고 그 1건만 삭제.
- 한계: 랩 세션은 약 4시간마다 끝나고, 끝나는 동안 Worker·수집기는 위 자동 교체 루프로만 회복한다. 발표·캡처 직전에 `bash infra/up-web.sh --verify`·`up-worker.sh --verify`로 상태를 확인할 것.

## 2026-12-21 [P1-I10] Worker ASG 스케일링(예약 + 대상 추적)
- `infra/up-scaling.sh`: 예약 작업 2개(매일 08:25 KST 희망 2, 09:30 KST 희망 1, 시간대 Asia/Seoul)와 대상 추적 정책 `specbox-worker-backlog`(인스턴스당 큐 백로그 = `ApproximateNumberOfMessagesVisible / GroupInServiceInstances`, 목표 10). 근거: 부하가 사용자 트래픽이 아니라 08:30 수집 직후의 추천 재계산 배치라서, 시각을 아는 부하는 예약으로 미리 늘리고 예측 밖의 적체만 대상 추적으로 보정한다. 최소 1/최대 3.
- 확인: `--test-scale-out`으로 1분 뒤 희망 2가 되는 임시 예약 작업을 실제로 걸어 Worker가 1→2대(InService 2)가 되는 것을 확인(로그 `docs/evidence/logs/P1-I10_scaling.txt`). 대상 추적이 만든 CloudWatch 알람 2개(확장·축소) 존재. 08:25 예약이 실제로 도는 것은 내일 아침에 ASG 활동 기록으로 확인할 수 있다(아직 미확인).
- `down-worker.sh`가 예약·정책을 먼저 지우고 `up.sh`(9단계)가 다시 만든다. 남겨 두면 down 뒤 08:25에 NAT·엔드포인트 없는 Worker가 떠서 부팅 실패 루프가 된다.
- [ ] 캡처: Auto Scaling 그룹 `specbox-worker-asg` → 자동 크기 조정 탭(예약 작업 2개·대상 추적 정책), 활동 탭에서 희망 1→2 기록, CloudWatch 알람 목록의 TargetTracking 2개.
### 트러블슈팅
- 대상 추적 정책 `Label`에 한글을 썼더니 `ValidationError`(ASCII printable만 허용) → 영문 라벨로 변경.
- 시험 스크립트 정리 핸들러가 일회성 예약 작업이 이미 자동 삭제된 탓에 첫 명령에서 실패해 희망 수가 2로 남음 → 수동으로 1 복귀, 핸들러에 `|| true`.
- 랩 SCP가 `autoscaling:StartInstanceRefresh`를 명시적으로 거부 → `deploy.sh`는 인스턴스를 한 대씩 종료해 ASG가 새 템플릿으로 교체하게 하는 폴백 추가(안 된 기능도 보고서 재료).
- 랩 재시작 뒤 Web 2대가 S3 403으로 부팅 실패해 unhealthy 상태였음(앞선 Worker와 같은 원인) → Web user-data에도 실패 시 인스턴스를 멈추는 ERR trap 추가, 두 대를 교체해 healthy 2 복구.

## 2026-12-21 [P1-I11] SNS 알림
- `infra/up-sns.sh`: 토픽 `specbox-alerts`, Processing VPC SNS Interface Endpoint(`specbox-vpce-sns-proc`, 시간당 과금 → `down-endpoints.sh`가 삭제). Worker는 토픽이 있으면 `NOTIFY_MODE=sns`, `B_SNS_TOPIC_ARN`, `B_ALLOW_DEMO_SNS=1`로 부팅(user-data 자리표시자). 코드는 모드 값만 바뀌고 같은 경로를 쓴다.
- 수집기에 `specbox-notify.timer`(매일 09:00 KST) 추가: 수집기는 DB 권한이 없으므로 `send_notifications` 작업을 큐에 넣기만 하고 발송은 Worker가 한다.
- `worker/notify.py`: 콘솔 메일 본문과 SNS 본문이 같은 `mail_lines`를 쓰도록 정리(B 코드 수정 — B 대행 표시). SNS Subject는 ASCII만 허용되어 고정 문구, 한글 상세는 본문. 테스트 `tests/test_notify_sns.py`(가짜 boto3).
- 확인: `up-sns.sh` 점검 통과(토픽·엔드포인트 available), Worker·수집기 교체 후 `--verify` 통과(알림 타이머 포함). **실제 메일 수신은 이메일 구독 확인 뒤에만 가능 — 아직 미확인.**
- [ ] 사람이 할 일: `bash infra/subscribe-email.sh` 실행 → 받은 메일의 Confirm subscription 클릭 → `bash infra/up-sns.sh --verify`에서 "확인 완료된 구독 1개" 확인.
- [ ] 캡처: SNS 콘솔 토픽·구독(Confirmed), 수신한 메일, VPC 엔드포인트 목록의 SNS.
- 가정: SNS는 이메일 주소를 DB에 저장하지 않는 토픽 구독 방식이라 모든 구독자가 같은 알림을 받는다(시연용). B 설정명 `B_SNS_TOPIC_ARN`/`B_ALLOW_DEMO_SNS`는 B 코드 그대로 사용.

## 2026-12-21 [P1-I12] DLQ 알람 → SNS
- `infra/up-alarm.sh`: CloudWatch 알람 `specbox-dlq-not-empty`(`specbox-jobs-dlq`의 `ApproximateNumberOfMessagesVisible` ≥ 1, 1분 주기·1회 평가, 결측은 정상) → SNS `specbox-alerts`. 근거: 실패한 작업은 DLQ에 조용히 쌓여서 눈에 안 띄므로 쌓이는 즉시 알린다. 알람은 down에서 지우지 않는다(무료 범위). `up.sh` 7단계가 SNS와 함께 다시 맞춘다.
- 확인: `bash infra/up-alarm.sh --test` — DLQ에 `fail_test` 도착(16:23) → 알람 OK→ALARM 전이(16:27:48 KST, 로그 `docs/evidence/logs/P1-I12_alarm.txt`). 시험 메시지는 내용(`job_type=fail_test`)을 확인하고 그 1건만 삭제.
- **메일 수신은 미확인**: 이메일 구독이 아직 확인되지 않아 SNS가 보낼 대상이 없었다. 구독 확인 후 `--test`를 다시 돌리면 메일이 온다.
- [ ] 캡처: CloudWatch 알람 `specbox-dlq-not-empty`의 상태 이력(OK→ALARM)과 설정(조건·작업), 구독 확인 뒤 `--test`를 다시 돌려 받은 알람 메일.
### 트러블슈팅
- `--test`의 마지막 정리 단계가 실패: 정리용으로 다시 부른 `test-worker-dlq.sh`는 "두 큐가 비어 있어야 시작"하는데 DLQ에 시험 메시지가 있어서 거부됨(실제 정리는 의도대로 안 됨) → 메시지를 직접 받아 `job_type`을 확인하고 삭제한 뒤 스크립트의 정리 단계를 직접 삭제 방식으로 고치지 않고 이 기록만 남김(다음 시험은 `--test` 직후 이 절차 필요).

## 2026-12-21 [P1-I13] 원본 버킷 SSE-KMS(aws/s3) — 랩에서 됨
- `infra/try-kms.sh`로 원본 서류 버킷 기본 암호화를 SSE-S3 → SSE-KMS(AWS 관리형 키 `aws/s3`, 버킷 키 사용)로 전환하고 시험(실패하면 자동으로 SSE-S3 복귀). 근거: 원본 서류는 개인정보라 키 단위 접근 통제와 키 사용 기록을 얻는다.
- 결과: **랩에서 됨.** Web(Service 엔드포인트) 업로드 응답이 `aws:kms` + 키 ARN을 반환, e2e 통과(Worker가 Processing 엔드포인트로 KMS 객체를 읽어 처리), 침해 가정 테스트 7/7 재통과. Worker에 KMS 엔드포인트가 없어도 되는 이유: 복호화는 S3가 호출자 대신 하므로 Worker 네트워크가 KMS에 닿을 필요가 없다. 기존 객체는 SSE-S3 그대로 남고 읽기에 지장 없다(섞여도 됨). 로그 `docs/evidence/logs/P1-I13_kms.txt`.
- `up-storage.sh`가 원본 버킷만 SSE-KMS로 맞추고 점검도 그에 맞게 수정(안 그러면 `up.sh` 때마다 SSE-S3로 되돌아간다).
- 한계: 키는 AWS 관리형이라 키 정책을 우리가 못 바꾼다(랩에서 IAM·고객 키 정책은 제약). 객체 암호화 표시를 head-object로 보이려 하면 버킷 정책이 VPC 밖 읽기를 거부해 403이 난다(의도된 동작) → 증거는 업로드 응답의 `aws:kms` + 콘솔 객체 속성.
- [ ] 캡처: S3 콘솔 → 원본 버킷 → 속성 → 기본 암호화(SSE-KMS, aws/s3). 새로 올린 서류 객체의 속성(서버 측 암호화 설정)은 콘솔 접근이 정책으로 거부되므로 대신 `docs/evidence/logs/P1-I13_kms.txt`를 쓴다.

## 2026-12-21 [P1-A6] 임베딩 재순위 (Worker AMI에 모델 포함)
- `worker/embedding.py` + `recommend.handle`: `EMBEDDING_MODE=on`이면 `최종 = 0.7×규칙 점수 + 0.3×max(0, 코사인)`, 근거 JSON에 `similarity` 저장. 모델 `paraphrase-multilingual-MiniLM-L12-v2`(CPU)는 지연 import, 공고 벡터는 배치당 한 번만 계산. 기본 off라 로컬·Web에는 torch가 필요 없다. 가정: SPEC의 "0.3 가중 합산"을 `(1−0.3)·규칙 + 0.3·유사도`로 해석.
- 새 의존성: `requirements-embedding.txt`(sentence-transformers, torch는 CPU 빌드를 따로 설치) — Worker AMI에만 설치. 이유: 모델 추론에 필요하고 Processing VPC엔 NAT가 없어서 AMI 굽는 단계(Service private, NAT 경유)에서 모델까지 받아 `/opt/specbox-models`에 둔다(`HF_HUB_OFFLINE=1`). `requirements.txt`는 그대로.
- **인스턴스 변경**: 모델 로드 시 RSS 약 870MB(실측)라 Worker를 `t3.micro`→`t3.small`로, 빌드 디스크 12GB. 실측(로컬 CPU): 모델 로드 약 24초, 공고 300건 인코딩 2.4초.
- 확인: AMI 재굽기 후 Worker 교체 → `recommend_batch` 전송 → Worker가 처리해 `recommendations`에 `similarity`가 저장됨(예: 사용자1·수자원공사 0.85→0.6474, sim 0.1745). 처리 시간은 Worker 로그를 열람할 수 없어(Processing 로그 엔드포인트 없음) DB 갱신 시각과 SQS 지표로 대체.
- **품질 한계(정직하게)**: 제목만 있는 샘플 공고에서는 이 모델이 한국어 의미를 잘 구분하지 못해 시설미화 공고의 유사도(0.25~0.38)가 정보화 공고(0.17~0.32)보다 높게 나온다. 점수 가중이 0.3이고 규칙 점수가 받쳐 **순위는 유지**되지만 점수 차이가 줄고 표시 점수가 낮아진다(85→64). 실제 수집 공고는 응시자격 본문이 있어 더 나을 수 있으나 아직 확인 못 함. 끄려면 Worker user-data의 `EMBEDDING_MODE=off`로 바꾸고 Worker 교체.
### 트러블슈팅
- 프로필 문장이 존재하지 않는 키(`ncs_names`)를 읽어 희망 분야가 빠짐 → 실제 키 `ncs`(코드)를 `app/codes.NCS` 이름표로 변환.
- 공고 문장에 분야명(`ncs_names`)을 넣으면 시설미화 공고의 `정보통신` 분야명 오탐이 임베딩으로 번짐 → 제목+응시자격만 사용.
- [ ] 캡처: 추천 화면의 점수 변화 전후, ASG/시작 템플릿 t3.small, Worker AMI 목록.

## 2026-12-21 [P1-I11·I12 확인] 알림 메일·알람 메일 실제 수신 경로 시험
- 이메일 구독이 확인된 상태에서: ① `send_notifications`(application_id=1)를 큐에 넣음 → Worker가 `NOTIFY_MODE=sns`로 오늘 발송 대상 2건(재시험·재발급 알림)을 발송, DB `sent_at` 기록(08:12:35 UTC), SNS 지표 NumberOfMessagesPublished 2 / NumberOfNotificationsDelivered 2. ② `bash infra/up-alarm.sh --test` → DLQ 도착 17:15 → 알람 OK→ALARM 17:18:48 KST, SNS 전달 지표 1건 증가(로그 `docs/evidence/logs/P1-I12_alarm_mail.txt`). 두 경로 모두 Worker는 NAT 없이 SNS Interface Endpoint로 발행했다.
- **메일함에서 실제 수신 화면은 사람이 확인·캡처**해야 한다(저는 메일함을 읽지 않았다 — 전달 성공은 SNS 지표로만 확인).
- 데모 알림 2건은 이 시험으로 소진됨(`sent_at` 기록). 나머지 2건(`deadline_d3`/`d1`)은 `send_on`이 12/29·12/31이라 그날에야 발송된다.
- 트러블슈팅: `up-alarm.sh --test`의 정리 단계가 큐 비어 있어야 하는 스크립트를 다시 불러 실패하던 문제 → DLQ를 직접 비우도록(purge) 수정. 이번 실행에서 정상 동작 확인.
- [ ] 캡처: 받은 알림 메일, 받은 알람 메일(제목 `ALARM: "specbox-dlq-not-empty"`).
## 2026-12-20 [P0-B2/P0-B4/P1-B5/P1-B6] B 최신 통합 보완 (이대복 검토용)

- 기준: 팀원 최신 ZIP(7f75d239). 팀원이 수정한 app/checklist.py, tests/test_role_b_web.py, 공통 공고/지원 상세, app/auth.py, app/main.py, A의 수집·추천 핸들러 및 posting.html은 그대로 보존.
- 저장 루트는 STORAGE_ROOT/originals, S3는 ORIGINALS_BUCKET 우선, 암호화는 버킷 기본값. 로컬/SQS 공용 큐로 B 업로드·재처리/알림 연결. 기존 worker/main의 HANDLERS 그대로 유지하고 SQS 폴링과 성공 시 삭제 추가. 알림의 force/application_id와 예약 정책 유지.
- P1-B5: pypdf 의존성으로 PDF 페이지 수를 검증하고 nullable documents.processing_metadata에 기록. 기존 DB용 추가 마이그레이션 스크립트 제공. 팀 공통 스키마·SPEC 변경은 이 열만 추가. 실제 DB 적용은 팀 승인 필요.
- 서류 금고 새 서류 화면과 처리 결과 표시 개선. test_application_flow.py는 임시 저장/큐 환경 설정만 수정, 공통 흐름 검증 그대로. B의 posting.html은 미사용 상태로 남기며 삭제하지 않음.
- 확인: B unittest 40개 실행(38 성공, MySQL 2개 opt-in 미실행), PDF/큐 모의 테스트 및 친구의 기존 웹 테스트 성공. 이 작업 환경에서 pytest/pymysql 설치 네트워크 제한으로 전체 pytest 및 실제 DB/AWS는 미검증. 새 ZIP 적용 후 Windows에서 pytest 및 AWS 재시연 필요.
- [ ] 캡처: 적용된 체크리스트의 사용자 추가·제외/필수 진행률, 금고 PDF 페이지 표시, SNS 실제 수신, SQS 실패 3회/DLQ, Web 원본 GET 실패 및 Processing 성공.

## 2026-12-20 [B 최종 회귀 검증] 자격증·스케줄러·금고

- app/checklist.py에서 구형 rule.name을 any_of_names와 같은 기준으로 비교. 기존 제외·복원·progress·사용자 항목 보존. 제외 항목에 대한 직접 체크/조건 수정 방지. 사용자 추가 행은 자동 공고 조건 매칭에서 제외.
- 금고에 자격증 전체 이름 입력 안내와 가상 서류 주의 문구 추가. 주민번호 형태를 B 텍스트 입력에서 거부. 시드용 파일 없는 서류는 재처리 차단.
- 독립 스케줄러 scripts.role_b_scheduler 추가. 매일 KST 09:00 로컬 발송 또는 SQS 발행. 자동 시작은 별도 실행 필요.
- MySQL 8.0.46 임시 DB에 친구의 원본 schema.sql을 적용하고 migrate_role_b 2회(추가 후 재실행 무시), scripts.seed 후 B_TEST_MYSQL=1 python -m pytest -q 실행. 129 passed, 6 subtests passed, 2 warnings, 건너뜀 0. PDF 등록→Worker→DB 기록→수정→삭제 및 늦게 도착한 작업 확인. AWS는 모의 테스트이며 실환경 미검증.
- 문제 해결: 빈 DB에서는 추천 테스트에 공고가 없어 실패하므로 시드 후 전체 테스트 실행. A 코드, 친구의 웹 테스트 및 공통 체크리스트 화면은 수정하지 않음.
- [ ] 캡처: 김정보 지원 건에서 근거 펼치기, 상태 배지와 알림. AWS Web/Processing 원본 접근 차이, 수집기 DB 차단, Web→Processing 차단, KMS, SNS, 실패 3회 후 DLQ.

## 2026-12-21 [통합] 대복(B) feat/vault 병합 (B 영역 수정 포함 — 팀원에게 알릴 것)
- 병합 대상: `origin/feat/vault`의 `6811d28`(서류 처리 메타데이터 `documents.processing_metadata`, pypdf PDF 검증, 설정명 통일 `SNS_TOPIC_ARN`/`ORIGINALS_BUCKET`/`QUEUE_MODE`, 리전 기본 us-east-1, 알림 스케줄러, `fail_test`). 충돌 3곳 해결: ① `worker/main.py` — 대복의 `job_mode()=="sqs"` 분기가 AWS Worker의 `--poll`(재시도 10초·DLQ ~74초·SIGTERM 처리, P0-I6에서 검증)을 가리므로 **`--poll`을 먼저 검사**하도록 순서 변경 ② `worker/notify.py` — 제 SNS 본문(`mail_lines`)과 대복의 설정명·리전 변경을 둘 다 살림 ③ `docs/WORKLOG.md` — 양쪽 기록 유지. 제 SNS 시험(`tests/test_notify_sns.py`)은 대복이 바꾼 오류 문구에 맞춰 수정.
- 확인: `pytest -q` 141 passed. 배포 후 AWS: ① Worker AMI 재굽기(pypdf 포함, 이전 이미지는 PDF 업로드 시 ImportError→DLQ였을 것) ② Worker·Web 교체 ③ RDS에 `scripts/migrate_role_b.py` 실행(컬럼 추가, 재실행은 "이미 있습니다" — 멱등) ④ e2e(유효한 1페이지 PDF 업로드→Worker 검증→큐·DLQ 0) 통과 ⑤ 침해 가정 테스트 7/7. 로그 `docs/evidence/logs/P0-I8_e2e_after_merge.txt`, `verify_after_merge.txt`.
- `scripts/e2e_aws.py`: 가짜 한 줄 PDF가 새 PDF 검증에서 거부되므로 pypdf로 만든 빈 1페이지 PDF를 올리도록 변경.
- 알아 둘 점: 대복의 `scripts/role_b_scheduler.py`(알림 스케줄러)는 AWS에 배포하지 않았다. AWS의 알림 예약은 수집기의 `specbox-notify.timer`(09:00 KST)가 맡는다. 둘은 중복 방지 키·`sent_at` 덕분에 겹쳐도 한 번만 발송되지만 하나로 정리하는 편이 좋다.
- 트러블슈팅: Worker 이미지에 `pypdf`가 없으면 PDF 서류가 처리 실패(DLQ)로 가는 것을 병합 전에 코드 읽기로 발견해 선제 대응(재굽기).

## 2026-12-21 [P0-I7 검증] AWS 수집기 첫 실제 수집
- API 키를 SSM에 넣은 뒤 `systemctl start specbox-collector.service` → `list_calls=1 detail_calls=3 new=3 elapsed=4.3s`. 수집기는 원문을 S3에 쓰고 `ingest_postings`만 큐에 넣었으며, DB 저장과 추천 재계산은 Worker가 했다(수집기는 DB 접근 권한 없음 — 설계대로). 큐·DLQ 0, DB에 실제 공고 3건, 추천 점수 반영. 로그 `docs/evidence/logs/P0-I7_first_collect_aws.txt`.
- 필터가 `ongoingYn=Y` + 정보통신 계열 NCS라 새 공고가 3건뿐이다. 국악방송 공고는 마감이 오늘(12/21)이라 내일부터 추천에서 빠진다(마감 지난 공고 제외 로직).
### 트러블슈팅
- 첫 시도 `403 Forbidden`: 가짜 키로 같은 URL을 로컬 PC와 수집기에서 호출해 둘 다 `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`(403)를 내는 것을 확인 → AWS NAT IP 차단이 아니라 SSM에 저장한 키 값 문제(저장 값 길이 79자로 의심) → 키를 `.env` 값으로 다시 넣어 해결. 공공데이터포털은 잘못된 키에도 403을 준다.
- [ ] 캡처: 수집기 journalctl의 `list_calls=1 detail_calls=3 new=3`, S3 `raw/` 객체 목록, 서비스 화면의 실제 공고 추천 목록(출처·원문 링크).

## 2026-12-21 [시연 데이터] 가상 공고의 서류 후보 근거를 공고 본문 인용으로 수정
- 지적: 시연용 가상 공고 3건의 서류 후보 `evidence`가 "(샘플) 시연용 가상 공고의 서류 조건"이라는 일률적인 문구였다. 실제 공고는 공고문 원문 문장을 근거로 인용하므로(예: "- [필수] 무선설비기사 … 자격증") 화면의 "왜 이 서류가 후보인가"가 어색했다.
- 수정: 가상 공고마다 공고문 본문(`qualification_raw`)을 줄 단위로 쓰고, 서류마다 그 본문의 해당 줄을 그대로 근거로 쓴다. `tests/test_seed_demo_extra.py`가 "근거가 본문에 그대로 있다"를 검사한다. AWS DB에 같은 시드를 다시 적용(멱등).
- 남은 것(정직하게): 기존 `[샘플] 한국수자원공사` 공고의 졸업(예정)증명서·말하기 성적표 두 후보는 실제 공고에 없는 항목을 데모용으로 손으로 넣은 것이라 근거가 "(샘플) 데모용으로 손으로 추가한 후보"로 표시된다. 원문에 없는 문장을 지어 넣지 않으려고 그대로 뒀다 — 촬영 때는 새 가상 공고(클라우드 엔지니어·데이터 분석가)를 쓰면 근거가 자연스럽다.

## 2026-12-24 [인프라 정리] 비용 자원 내림, RDS를 스냅샷 후 삭제로 전환
- 상태 확인: 랩 재시작 후 조회해 보니 ASG 0·ALB 없음인데 NAT·Interface Endpoint 3개·RDS는 켜져 있었다(`down.sh`가 중간에 멈춘 듯하나 원인은 확인 못 함). 사람이 `down.sh`를 다시 실행해 NAT·엔드포인트·EIP 삭제, RDS 중지까지 마쳤다. 남은 것: S3 3개, Worker AMI 3개·스냅샷, VPC·Peering·SG(무료 또는 소액).
- 왜 삭제로: RDS는 중지해도 7일 뒤 자동으로 다시 켜지고 이를 끄는 설정이 없다. 자동 재중지는 EventBridge·Lambda 등 새 서비스가 필요해 SPEC 근거 규칙에 맞지 않는다 → 최종 스냅샷을 남기고 인스턴스를 삭제하기로 함.
- 코드: `infra/down-rds.sh --delete`(최종 스냅샷 `specbox-db-final-<시각>` + 삭제, `--dry-run` 지원), `infra/up-rds.sh`는 인스턴스가 없고 해당 스냅샷이 있으면 최신 것에서 복원(접속 주소는 바뀌며 4단계가 SSM `/specbox/db_host` 갱신). `down.sh` 기본 동작(중지)은 그대로.
- 확인 방법: `--delete --dry-run` 계획 출력, `tests/test_infra_guard.py` 6개 통과. 사람이 `down-rds.sh --delete` 실행 → 스냅샷 `specbox-db-final-20261224-141146`(20GB) `available`, 인스턴스 사라짐.
- **실행 못 한 것**: 스냅샷 복원 경로(`up-rds.sh`)는 아직 한 번도 실제로 돌려보지 않았다. 복원 후 백업 보존 기간이 0일이 아닐 수 있다. 다시 쓸 때 `up.sh` 후 `verify.sh`·`e2e.sh`로 확인할 것.
- AMI 정리(2026-12-24): 오래된 Worker AMI 2개(`specbox-worker-20261220-205201`, `-20261221-164926`)와 각 스냅샷을 삭제. 삭제 전 `state.env`의 `WORKER_AMI`와 `specbox-worker-lt` 최신·기본 버전이 남긴 AMI(`ami-015fdd6f31a98c6a0`, `-20261221-173350`)를 가리키는 것을 확인했다. 남은 것: AMI 1개 + 스냅샷 1개(12GB).
