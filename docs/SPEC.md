# 스펙박스(SpecBox) SPEC

> 공고를 고르면, 필요한 서류가 따라옵니다.

- 기준일: 2026-12-18. 마감: **2026-12-21**.
- 이 문서가 이제 **유일한 기준**이다. 예전 Claude Docs 문서(팀 문서·인프라 가이드·통합 문서)와 다르면 이 문서를 따른다.
- 작업 규칙은 루트의 `CLAUDE.md`.

---

## 1. 제품

### 1-1. 한 줄 정의
공공기관 취업 준비생에게 전공·희망 직무에 맞는 채용 공고를 추천하고, 공고에서 뽑은 제출서류 후보를 내 서류 금고와 대조해 **준비할 서류와 마감 일정**을 알려 주는 웹 서비스.

### 1-2. 핵심 흐름 (데모 시나리오 순서와 같다)
1. 사용자가 프로필(희망 NCS 직무, 지역, 학력, 보유 자격증·어학)을 입력한다.
2. **추천 공고 목록**: 매일 수집한 공고 중 맞는 것을 점수순으로 보여 주고, 왜 추천했는지(일치한 조건·키워드)를 표시한다.
3. **공고 상세**: 원문 정보, 응시자격 요약 키워드, 공고문 받기 링크, 원문 이동 버튼.
4. **지원 건 등록** → 공고의 제출서류 자동 후보로 **체크리스트** 생성 → 사용자가 공고문을 보고 항목을 추가·제외.
5. **서류 금고**와 대조해 항목마다 `준비됨 / 없음 / 재발급 필요 / 재응시 필요` 표시, 진행률.
6. 마감 D-3, D-1과 재발급·재응시 필요 시 **이메일 알림**.

### 1-3. 차별점 ("한 스푼")
공고 추천 서비스(링커리어·원티드 등)와 서류 보관(전자문서지갑)은 따로 있지만, **공고 원문에서 제출서류 후보를 뽑아 내 서류와 자동 대조**하는 연결이 없다. 이 연결이 스펙박스의 핵심이다. 제출서류 전용 필드가 API에 없어서 "자동 후보 + 사용자 보정" 방식이며, 이 한계를 숨기지 않고 화면(근거 문장 표시)과 보고서에 밝힌다.

---

## 2. 현재 상태 (2026-12-18)

| 영역 | 상태 |
|---|---|
| 로컬 개발 환경 | ✅ WSL + venv + docker-compose MySQL 8, 스키마 7개 테이블 |
| 데이터 소스 | ✅ 공공데이터포털 15125273 승인(2028-11-27까지). 고용24는 개인회원 사용 불가라 폐기 |
| `collector/parse.py`, `fetch.py` | ✅ P0-A1~A2: 순수 함수 분리, 키워드 추출(A4), 수집 main(S3 저장 → 큐, DB 미사용) |
| `worker/` | ✅ P0-A3 ingest, P0-A5 추천 점수, `--once` 로컬 실행 |
| 웹 `app/` | ✅ P0-C1~C5·C7: 사용자 선택(쿠키)·프로필·추천 목록 `/`·공고 상세 `/postings/{id}`·체크리스트 `/applications/{id}`·서류 금고 `/vault`·알림 `/role-b/notifications`, `/health`는 DB 확인(503) / ⏸ P0-C6(화면 품질: 모바일 폭·빈 상태 다듬기)는 AWS 이후로 미룸 |
| 서류 금고·체크리스트·알림 (B 영역) | ✅ `feat/vault`(rinda1234) 병합 후 새 스키마에 맞춤 + `excluded`·사용자 추가·진행률 보완 = **B 대행 부분 있음**(WORKLOG "B 통합"·"C5"). Worker가 `send_notifications`·`process_document`·`fail_test`를 처리 |
| AWS 인프라 | ✅ P0-I1~I8 랩 계정에 생성·검증(네트워크·S3·SQS·RDS·Web ALB+ASG·Worker·수집기·침해 가정 테스트 7/7·e2e). P0-I9 `down.sh`→`up.sh` 실제 사이클 검증 완료(2026-12-21: 내림 7분, 복원 후 e2e·침해 가정 7/7·Worker 시험 재통과). 수집기의 실제 수집은 API 키(SSM) 입력 전이라 미확인. P1(I10 스케일링·I11 SNS·I12 알람·I13 KMS)은 미착수. 설계와 설정값은 이 문서 5절 |

확인된 API 사실 (`samples/alio_*.json`이 증거):
- 기본 주소 `https://apis.data.go.kr/1051000/recruitment`, 목록 `/list`, 상세 `/detail?sn=`, JSON.
- `resultCode`는 **정수 200**으로 온다(문자열 비교하면 항상 실패).
- 응답 날짜는 `YYYYMMDD`, 요청 파라미터 날짜는 `YYYY-MM-DD`.
- **목록 응답의 `files`, `steps`는 빈 배열.** 첨부파일은 상세에서만 온다 → 새 공고만 상세 호출(증분 수집).
- `steps`는 전형 단계가 아니라 모집분야 목록에 가깝고 값이 대부분 비어 있어 쓰지 않는다.
- 우대사항(`prefCn`, `prefCondCn`)은 취업지원대상자·장애인 등 **사회형평 가점 목록**이라 역량 키워드로 쓸 수 없다.
- NCS 코드 필터만으로는 추천이 부정확하다. 예: sn=307319 "시설미화원" 공고가 통신기사 분야 때문에 정보통신(R600020)으로 잡힘 → 재순위가 필요한 근거.
- 현재 필터(정보통신·신입·진행중·대체인력 제외)로 하루 7~9건.

---

## 3. 데이터 계약

### 3-1. DB
`db/schema.sql`이 기준. 7개 테이블: `users`, `postings`, `recommendations`, `documents`, `applications`, `checklist_items`, `notifications`.

P1-B5: `documents.processing_metadata` (nullable JSON)은 Processing 검증 후 `size_bytes`, `extension`, `pdf_pages`, `validated_at` 및 링크 전용 여부를 기록한다. 기존 DB는 `db/migrations/role_b_processing_metadata.sql`을 한 번 적용한다.

**P0-C1에서 반영한 것 (2026-12-20)**
- `users.desired_fields`는 JSON **객체**로 쓴다: `{"ncs": ["R600020"], "regions": ["R3024"], "edu": "R7050"}`. (기존 "JSON 배열" 설명은 폐기)
- `users.skills`는 보유 자격증·키워드 문자열 배열: `["정보처리기사", "AWS", "Python"]`.
- 로그인 없이 데모 사용자를 고르는 방식이라 비밀번호 컬럼은 추가하지 않는다.
- `recommendations.matched_keywords`는 키워드 배열이 아니라 **근거 객체**다: `{"keywords": ["Python"], "ncs": ["R600020"], "regions": ["R3012"], "edu_ok": true, "penalized": false}` (P0-A5). 칩은 `keywords`, "왜 추천했는지"는 나머지로 보여 준다.
- 코드표(`app/codes.py`)는 샘플 응답에서 확인된 NCS·지역·학력 코드만 담았다(공식 코드정의서 전체 아님). 학력 코드 중 확인된 것: R7010 학력무관, R7050 대졸(4년), R7060 석사, R7070 박사.

### 3-2. `postings` ↔ API 필드
| 컬럼 | API 필드 / 규칙 |
|---|---|
| `source`, `source_id` | `'alio'`, `recrutPblntSn`. 손으로 넣은 공고는 `'sample'` |
| `org_name`, `title` | `instNm`, `recrutPbancTtl` |
| `opened_on`, `deadline` | `pbancBgngYmd`, `pbancEndYmd` (YYYYMMDD → DATE) |
| `ncs_codes`, `ncs_names` | `ncsCdLst`, `ncsCdNmLst` (쉼표 문자열 그대로) |
| `region_codes`, `edu_codes`, `hire_type_codes`, `recrut_se` | `workRgnLst`, `acbgCondLst`, `hireTypeLst`, `recrutSe` |
| `headcount` | `recrutNope` |
| `qualification_raw`, `preference_raw`, `process_raw` | `aplyQlfcCn`, `prefCn`, `scrnprcdrMthdExpln` → `clean_text` |
| `preference_tags` | `prefCondCn` |
| `files` | `[{"name","type","url"}]`, type: A 공고문 / B 입사지원서 / C 직무기술서 / Z 기타 |
| `source_url` | `srcUrl` |
| `required_docs` | `extract_required_docs()` 결과 (3-3) |
| `keywords` | `extract_keywords()` 결과 (P0-A4) |
| `raw_json` | 응답 원문 전체 |

**upsert 함정**: 기존 공고를 목록 데이터로 갱신할 때 `files`, `raw_json`은 갱신 대상에서 뺀다(목록의 `files`는 항상 `[]`라 상세에서 받은 첨부가 지워진다).

### 3-3. `required_docs` (A → B 접점)
```json
[
  {"doc_type": "certificate", "label": "국가기술자격증 사본 (택1)",
   "rule": {"any_of_names": ["에너지관리기사", "공조냉동기계기사"]}, "optional": false,
   "evidence": "- (기사 이상) 에너지관리기사, 공조냉동기계기사, …"},
  {"doc_type": "other", "label": "경력증명서", "rule": {"text": "경력증명서"}, "optional": false, "evidence": "…"},
  {"doc_type": "other", "label": "취업지원대상자 증명서 (해당자)", "rule": {"text": "취업지원대상자 증명서"}, "optional": true, "evidence": "…"},
  {"doc_type": "graduation_expected", "label": "졸업(예정)증명서", "rule": {"issued_within_months": 3}, "optional": false},
  {"doc_type": "english_speaking", "label": "어학 말하기 성적표",
   "rule": {"any_of": [{"test": "OPIc", "min": "IM2"}, {"test": "TOEIC_SPEAKING", "min": "IM3"}]}, "optional": false}
]
```
- 지원 건 등록 시 이 배열을 `checklist_items`로 **복사**(`origin='auto'`)하고, 이후 보정(추가 `origin='user'`, 제외 `state='excluded'`)은 `checklist_items`에만 한다. `required_docs`는 수집 때마다 덮어써지기 때문이다.
- sn=307319의 정답 출력은 위 첫 세 항목(자격증 13개). 회귀 테스트로 고정한다.

### 3-4. 상태값
| 항목 | 값 |
|---|---|
| `doc_type` | `resume`, `enrollment`, `graduation`, `graduation_expected`, `transcript`, `english_score`, `english_speaking`, `certificate`, `portfolio`, `other` |
| `checklist_items.state` | `ready`, `missing`, `reissue_needed`, `retest_needed`, `excluded` |
| `checklist_items.origin` | `auto`, `user` |
| `notifications.kind` | `deadline_d3`, `deadline_d1`, `reissue_reminder`, `retest_reminder` |

진행률 = `ready` 수 / (`excluded`·`optional` 제외한 항목 수).
판정 규칙은 `docs/ROLE_B.md` 4-2절을 그대로 따른다(증명서 `issued_within_months`, 어학 `expires_on`·`min`, 자격증 `any_of_names` 부분 일치, `other`는 수동).
등급 순서: OPIc `NL<NM<NH<IL<IM1<IM2<IM3<IH<AL`, TOEIC Speaking `NL<NM<NH<IL<IM1<IM2<IM3<IH<AL<AM<AH`(공식표 미확인 — 보고서에 명시).

### 3-5. SQS 메시지
```json
{"job_type": "ingest_postings", "payload": {"s3_key": "raw/2026-12-19/list.json", "detail_keys": ["raw/2026-12-19/307319.json"]}, "requested_at": "2026-12-19T00:00:00Z", "attempt": 1}
```
| `job_type` | 보내는 쪽 | 하는 일 |
|---|---|---|
| `ingest_postings` | 수집기 | S3 원문 읽기 → 파싱 → `postings` upsert → 끝나면 `recommend_batch` 넣기 |
| `recommend_batch` | Worker / 웹(프로필 저장 시 `user_ids`) | 추천 점수 재계산 → `recommendations` |
| `process_document` | 웹(서류 업로드 후) | 원본 확인(Processing만 읽기 가능) → 메타 검증 → 체크리스트 재계산 |
| `send_notifications` | 스케줄 | 오늘 보낼 알림 발송, `sent_at` 기록 |
| `fail_test` | 사람(시연용) | 일부러 예외 → 3회 후 DLQ 이동 시연 |

`QUEUE_MODE=local`이면 메시지를 즉시 같은 프로세스에서 처리한다(또는 로컬 파일 큐). 핸들러 함수는 두 모드에서 같다.

### 3-6. S3
| 버킷 | 경로 | 접근 |
|---|---|---|
| `specbox-originals-<접미사>` | `{user_id}/{document_id}.{ext}` | 쓰기: Service 엔드포인트만 / 읽기: Processing 엔드포인트만 |
| `specbox-postings-<접미사>` | `raw/{YYYY-MM-DD}/list.json`, `raw/{YYYY-MM-DD}/{sn}.json` | 수집기 쓰기, Worker 읽기 |
| `specbox-logs-<접미사>` | Flow Logs | 삭제 거부 정책(P2) |

`STORAGE_MODE=local`이면 `./.storage/<버킷 논리명>/<경로>`에 저장한다.

### 3-7. 알림 `dedup_key`
`{application_id}:{kind}:{send_on}` (UNIQUE). INSERT 충돌 = "이미 예약됨"으로 처리. 09:00 KST(=00:00 UTC) 발송. 이미 지난 `send_on`은 만들지 않는다.

---

## 4. 작업 목록

우선순위: **P0 = 데모·평가에 없으면 안 됨**, P1 = 있으면 점수 오름, P2 = 시간 남으면. 각 작업의 "완료 기준"을 만족해야 끝난 것이다.

### 4-A. 공고 파이프라인 (A)
| ID | 작업 | 완료 기준 |
|---|---|---|
| P0-A1 | `alio_collector.py`를 `collector/parse.py`(순수 함수: `clean_text`, `parse_ymd`, `to_posting`, `extract_required_docs`, `find_line`, `make_doc`)와 `collector/fetch.py`(API 호출)로 분리. 기존 동작·출력 그대로 | `tests/test_parse.py`: sn=307319 → 자격증 13개(통신기사·산업기사 없음), 경력증명서, 취업지원대상자(optional); 졸업(예정)과 졸업 중복 없음; `parse_ymd("2026-12-01") is None` |
| P0-A2 | `fetch.py` main: 목록 → S3(`postings`) `list.json` 저장 → DB에 없는 sn만 상세 → `{sn}.json` 저장 → `ingest_postings` 메시지. **수집기는 DB에 직접 쓰지 않는다**(Service VPC 수집기는 RDS 접근 불가 설계). 단 "DB에 있는 sn"을 알아야 하므로, 이미 수집한 sn 목록은 S3의 `state/known_sn.json`에서 읽는다(Worker가 ingest 후 갱신) | 로그 `[collector] list_calls=1 detail_calls=N new=N elapsed=…s`; 두 번째 실행에서 `detail_calls=0` |
| P0-A3 | `worker/jobs/ingest.py`: S3 원문 → `to_posting` + `extract_required_docs` + `extract_keywords` → upsert(3-2 함정 반영) → `known_sn.json` 갱신 → `recommend_batch` | 같은 메시지 두 번 처리 후 `COUNT(*)` 동일 |
| P0-A4 | `extract_keywords(posting)`: 응시자격의 자격증 이름 + `ncs_names` + 작은 사전(`collector/keywords.py`: IT 기술·자격증·어학 50개 안팎) 매칭. 최대 8개 | sn=307319에서 자격증·"정보통신" 등이 나오고 사회형평 문구는 안 나옴 |
| P0-A5 | `worker/jobs/recommend.py` 규칙 기반 점수: NCS 일치 0.4 + 키워드(사용자 skills ∩ posting keywords) 0.3 + 지역 0.15 + 학력 조건 충족 0.15. 제목·직무명에 사용자 희망 분야 키워드가 전혀 없으면 감점 0.2(시설미화원 같은 오탐 억제). `matched_keywords`에 근거 저장 | 데모 사용자 기준 시설미화원 공고가 정보통신 공고들보다 아래 |
| P1-A6 | 임베딩 재순위: `paraphrase-multilingual-MiniLM-L12-v2`(CPU)로 프로필 문장 vs 공고 제목+응시자격 코사인 유사도를 점수에 0.3 가중 합산. 모델은 Worker AMI에 미리 포함 | 처리 시간 로그(`[recommend] users=… postings=… elapsed=…`) — Worker ASG 근거 자료 | (✅ 구현·Worker 동작 확인 2026-12-21, t3.small, 품질 한계는 WORKLOG)
| P2-A7 | 수집 대상 확대(NCS 여러 코드, 경력 포함) | — |

### 4-B. 서류·체크리스트·알림 (원래 B 담당 — 대행 시 WORKLOG에 표시)
| ID | 작업 | 완료 기준 |
|---|---|---|
| P0-B1 | `app/checklist.py`: `judge_item`, `progress`, `build_checklist`, `add_user_item`, `exclude_item` (`docs/ROLE_B.md` 4절) | `tests/test_checklist.py`: ready·missing·reissue_needed·retest_needed·excluded·optional 각 1케이스 이상, 5/31의 3개월 전 같은 말일 처리 |
| P0-B2 | `app/storage.py` `save_file` (local/s3). **원본 다운로드 함수는 만들지 않는다** | 업로드 후 `.storage/originals/...`에 파일 |
| P0-B3 | 서류 금고 CRUD 화면 (`/vault`) | 업로드·수정·삭제 후 체크리스트 자동 재계산 |
| P0-B4 | 알림: `worker/jobs/notify.py` 예약(`schedule_for_application`) + 발송(`send_due`), `NOTIFY_MODE=console|sns` | 같은 지원 건에 두 번 예약해도 행 수 동일; console 모드에서 메일 본문 출력 |
| P1-B5 | `process_document` 작업: Worker가 원본을 S3에서 읽어(Processing 엔드포인트로만 가능) 파일 크기·확장자·PDF 페이지 수 확인 후 `documents`에 기록 | AWS에서 Web은 원본 GET이 AccessDenied, Worker는 성공 |
| P1-B6 | `fail_test` 작업으로 DLQ 시연 | 3회 수신 후 DLQ에 메시지 |

### 4-C. 웹 (공통)
| ID | 작업 | 완료 기준 |
|---|---|---|
| P0-C1 | 설정·DB 모듈(`app/settings.py`, `app/db.py`), 스키마 3-1 반영, 시드 스크립트 `scripts/seed.py`(데모 사용자 2명 + 가짜 서류 + `samples/` 공고 2건을 `source='sample'`로) | `python -m scripts.seed` 후 화면에 데이터 |
| P0-C2 | 데모 사용자 선택(쿠키) + 프로필 편집(`/profile`): NCS·지역·학력은 코드표 드롭다운(정보통신 R600020 등 코드정의서 값), 자격증·스킬 입력 | 저장 시 `recommend_batch` 발행 |
| P0-C3 | `/` 추천 목록: 기관·제목·D-day·점수·일치 키워드 칩 | 데모 사용자에 정보통신 공고가 위 |
| P0-C4 | `/postings/{id}` 상세: 기본 정보, 키워드, 응시자격 원문(접기), **"원문 공고로 이동"(`source_url`)**, **"공고문 받기"(`files` type A)**, 하단 출처 "출처: 공공데이터포털 재정경제부_공공기관 채용정보 조회서비스", "지원 건으로 등록" 버튼 | 출처·링크 둘 다 보임 |
| P0-C5 | `/applications/{id}` 체크리스트: 진행률, 상태 배지, `evidence` 펼치기, 항목 추가(빠른 추가: 졸업(예정)·성적·어학·자격증·경력)·제외, 알림 예정 목록, 안내문 "제출서류는 공고문을 기준으로 확인하세요" | 데모 시나리오 1-2의 4~6단계가 화면에서 끝까지 됨 |
| P0-C6 | 화면 품질: 공통 레이아웃, 모바일 폭에서 깨지지 않음, 빈 상태 문구. CSS는 직접 작성(빌드 도구 없이 `static/style.css`) | 스크린샷 4장(목록·상세·체크리스트·금고)이 발표에 쓸 만함 |
| P0-C7 | `/health`는 DB 연결까지 확인(`SELECT 1`), 실패 시 503 | ALB 헬스체크가 DB 장애를 감지 |

### 4-I. AWS 인프라 (`infra/`)
| ID | 작업 | 완료 기준 |
|---|---|---|
| P0-I1 | `infra/up-network.sh`: VPC 3, 서브넷 8, IGW, NAT, 라우트 4, Peering 2, SG 6 (5-2) | 두 Peering Active, `rt-proc`·`rt-data`에 0.0.0.0/0 없음 |
| P0-I2 | `infra/up-storage.sh`: 버킷 3(퍼블릭 차단, SSE-S3), S3 Gateway Endpoint 2, 원본 버킷 정책(5-4), SQS `specbox-jobs`(가시성 300초, DLQ 최대 수신 3) + `specbox-jobs-dlq`, SQS Interface Endpoint(Processing) | Processing EC2에서 NAT 없이 `aws sqs receive-message` 성공 (안 되면 대체안 5-6) |
| P0-I3 | RDS MySQL 8.0 `db.t3.micro` 단일 AZ, 서브넷 그룹(Data a·b), `sg-rds`, 스키마 적용. DB 비밀번호는 SSM `/specbox/db_password` | Web에서 접속, 테이블 7개 |
| P0-I4 | 배포 방식: 앱 코드는 `specbox-postings` 버킷의 `deploy/specbox.tar.gz`로 올리고, user-data가 받아서 실행(Service는 NAT로 pip 가능). `infra/deploy.sh`가 tar 업로드 + ASG 인스턴스 새로 고침 | — |
| P0-I5 | Web: 시작 템플릿(AL2023, t3.micro, `sg-web`, `LabInstanceProfile`, user-data로 uvicorn 8000을 systemd로) + 대상 그룹(`/health`) + ALB(80) + ASG(최소·희망 2, 최대 4, svc-private-a·b) | ALB 주소로 웹 접속, 인스턴스 1대 종료해도 응답 유지 → ASG가 복구 |
| P0-I6 | Worker AMI: Service VPC 임시 인스턴스에서 패키지(+P1이면 모델) 설치 후 AMI 생성 → Processing의 Worker ASG(최소 1, 최대 3)가 그 AMI로 `python -m worker.main` systemd 실행 | Worker 로그에 메시지 처리 기록 | **구현 메모:** AMI에는 패키지(venv)만 굽고 앱 코드는 부팅 때 S3에서 받는다. Worker가 SSM에서 DB 정보를 읽도록 SSM Interface Endpoint를 추가했다(5-3).
| P0-I7 | 수집기: Service private의 EC2 1대(`sg-collector`, RDS 허용 목록에 없음), cron 08:30 KST `python -m collector.fetch` | 다음 날 아침 자동 수집 로그 (데모 때는 수동 실행으로 대체 가능) |
| P0-I8 | 침해 가정 테스트 스크립트 `infra/verify.sh` + 결과 저장 (5-5) | 4개 테스트 결과가 `docs/evidence/logs/verify.txt` |
| P0-I9 | `infra/down.sh`: NAT·ALB·Interface Endpoint 삭제, ASG 0, RDS 중지 / `infra/up.sh` 재생성 | 하루 끝에 실행 |
| P1-I10 | Worker ASG 스케일링: 예약 작업(08:25 KST 희망 2 → 09:30 KST 희망 1) + 대상 추적(`ApproximateNumberOfMessagesVisible` 기반 백로그) | 수집 시각에 인스턴스 증가 캡처 | (✅ 구현·스케일 아웃 시험 통과(2026-12-21))
| P1-I11 | SNS 토픽 `specbox-alerts` + 이메일 구독, Processing에 SNS Interface Endpoint, `NOTIFY_MODE=sns` | 실제 메일 수신 캡처 | (✅ 구현, 알림 발송·SNS 전달 확인 2026-12-21)
| P1-I12 | CloudWatch 알람: DLQ 메시지 ≥1 → SNS | 알람 발생 캡처 |
| P1-I13 | 원본 버킷 SSE-KMS(AWS 관리형 키 `aws/s3`) 테스트. 랩에서 안 되면 SSE-S3 유지하고 기록 | 객체 암호화 표시 캡처 | (✅ 랩에서 SSE-KMS 동작 확인, 2026-12-21)
| P2-I14 | VPC Flow Logs → 로그 버킷 (3 VPC), Glacier 수명 주기 | — |

---

## 5. 인프라 설정값

### 5-1. 네트워크
| VPC | CIDR | 서브넷 (AZ) | 용도 |
|---|---|---|---|
| Service | 10.10.0.0/16 | svc-public-a 10.10.1.0/24 (a), svc-public-b 10.10.2.0/24 (b) | ALB, NAT |
| | | svc-private-a 10.10.11.0/24 (a), svc-private-b 10.10.12.0/24 (b) | Web, 수집기 |
| Processing | 10.20.0.0/16 | proc-private-a 10.20.11.0/24 (a), proc-private-b 10.20.12.0/24 (b) | Worker, Interface Endpoint |
| Data | 10.30.0.0/16 | data-db-a 10.30.21.0/24 (a), data-db-b 10.30.22.0/24 (b) | RDS |

DNS 확인·DNS 호스트 이름 모두 켬. 이름 `specbox-<vpc>-<역할>`, 태그 `Project=specbox`.

| 라우트 테이블 | 서브넷 | 경로 |
|---|---|---|
| rt-svc-public | svc-public-a,b | 0.0.0.0/0→IGW |
| rt-svc-private | svc-private-a,b | 0.0.0.0/0→NAT, 10.30.0.0/16→pcx-svc-data, S3 GW Endpoint |
| rt-proc | proc-private-a,b | 10.30.0.0/16→pcx-proc-data, S3 GW Endpoint (기본 경로 없음) |
| rt-data | data-db-a,b | 10.10.0.0/16→pcx-svc-data, 10.20.0.0/16→pcx-proc-data |

### 5-2. 보안 그룹
| 이름 | VPC | 인바운드 |
|---|---|---|
| sg-alb | Service | 80 ← 0.0.0.0/0 |
| sg-web | Service | 8000 ← sg-alb |
| sg-collector | Service | 없음 |
| sg-worker | Processing | 없음 (EC2 Instance Connect Endpoint용 22만 필요 시) |
| sg-endpoint | Processing | 443 ← 10.20.0.0/16 |
| sg-rds | Data | 3306 ← sg-web, sg-worker (피어 SG 참조가 안 되면 svc-private·proc-private 서브넷 CIDR로) **sg-collector는 넣지 않음** |

### 5-3. AWS 구성별 근거 (보고서·발표용 — 바꾸면 여기도 고칠 것)
| 구성 | 쓰는 이유 (상황 → 패턴) |
|---|---|
| VPC 3개 분리 | 인터넷을 받는 웹, 개인 서류 원본을 다루는 처리, DB를 침해 반경으로 나눔. 웹이 뚫려도 원본 읽기·처리 서버 접근이 막힘 |
| Peering 2개(비전이) | Service↔Processing 직접 경로를 일부러 없앰. 세 VPC뿐이라 TGW는 근거 부족 |
| Processing 무 NAT + Endpoint | 원본을 다루는 서버가 인터넷으로 데이터를 내보낼 경로 자체를 제거. AWS 서비스만 Endpoint로 |
| S3 버킷 정책 `aws:SourceVpce` | "업로드는 웹, 열람은 처리 서버만"을 IAM이 아닌 네트워크 출처로 강제(랩은 IAM을 못 만듦) |
| ALB | 인터넷 진입점을 하나로 만들고 Web을 프라이빗에 숨김, 헬스체크로 장애 인스턴스 제외. **트래픽 분산이 주목적이 아님** |
| SSM Interface Endpoint (Processing) | **I6에서 추가.** 무 NAT인 Worker가 DB 비밀번호를 SSM Parameter Store(SecureString)에서 읽으려면 필요. 대안(비밀번호를 user-data·AMI에 넣기)은 비밀값이 시작 템플릿·이미지에 남아 CLAUDE.md 3절 위반 |
| Web ASG 최소 2 | 한 대가 죽어도 서비스 유지(가용성), 자동 복구 |
| SQS + DLQ | 수집·추천·알림을 웹 요청과 분리, 실패 작업 3회 재시도 후 격리해 전체 배치가 멈추지 않게 |
| Worker ASG 예약+대상 추적 | 부하는 사용자 트래픽이 아니라 **매일 아침 수집·추천 재계산·알림 배치**에서 생김(교수님이 "채용 시즌 트래픽" 전제를 반려). 배치 직전 미리 늘리고 큐 적체로 보정 |
| RDS 단일 AZ | 랩 제약(Multi-AZ 불가). 보고서에 한계로 명시 |
| SNS | 마감·재발급 알림 이메일 |
| KMS(시도) | 개인 서류 원본 암호화 키 분리 |
| 멱등성(UNIQUE+upsert, dedup_key) | SQS 재전송·배치 재실행에도 중복 저장·중복 메일 없음 |
| 증분 수집 | API 하루 한도(기능별 1,000건) 대응, 새 공고만 상세 호출 |

### 5-4. 원본 버킷 정책
```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Sid": "DenyReadExceptProcessing", "Effect": "Deny", "Principal": "*", "Action": "s3:GetObject",
     "Resource": "arn:aws:s3:::specbox-originals-<접미사>/*",
     "Condition": {"StringNotEquals": {"aws:SourceVpce": "<Processing S3 vpce ID>"}}},
    {"Sid": "DenyWriteExceptService", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObject",
     "Resource": "arn:aws:s3:::specbox-originals-<접미사>/*",
     "Condition": {"StringNotEquals": {"aws:SourceVpce": "<Service S3 vpce ID>"}}}
  ]
}
```
이 정책이 걸리면 콘솔에서도 원본을 열 수 없다(의도된 동작). 데모 서류는 웹으로 올린다.

### 5-5. 침해 가정 테스트 (`infra/verify.sh`)
| # | 가정 | 실행 위치 | 기대 결과 |
|---|---|---|---|
| 1 | 웹 서버가 털려 원본을 빼내려 함 | Web 인스턴스 | `aws s3 cp s3://specbox-originals-…/<key> .` → AccessDenied (업로드는 성공) |
| 2 | 수집기가 털려 DB에 접근하려 함 | 수집기 인스턴스 | `nc -zv <RDS> 3306` 타임아웃 (SG 차단) |
| 3 | 처리 서버가 털려 외부로 유출하려 함 | Worker 인스턴스 | `curl -m 5 https://example.com` 실패 (경로 없음) |
| 4 | 웹에서 처리 서버로 이동하려 함 | Web 인스턴스 | Worker 프라이빗 IP로 연결 실패 — 테스트 동안만 sg-worker에 10.10.0.0/16 ICMP를 열어 SG가 아닌 **경로 부재**로 막힘을 보임 |
| 5 | 정상 경로 | Worker 인스턴스 | 원본 GET 성공, SQS 수신 성공 |

### 5-6. 대체안 (랩에서 안 될 때)
| 문제 | 대체안 |
|---|---|
| SQS Interface Endpoint가 랩에서 안 됨 | Processing에 NAT 추가(설계 후퇴를 보고서에 기록, 테스트 3은 "NAT 있음"으로 수정) |
| 피어 VPC 보안 그룹 참조 안 됨 | 서브넷 CIDR로 허용 |
| SSM Session Manager 접속 안 됨 | EC2 Instance Connect Endpoint |
| SSE-KMS 안 됨 | SSE-S3 유지 |
| 시간 부족으로 Worker ASG 못 만듦 | Worker 단일 EC2 + 수동 스케일 시연은 포기, 보고서에 설계만 |

---

## 6. 일정 (3일)

| 날짜 | 목표 | 끝났다는 기준 |
|---|---|---|
| 12/19 (D-2) | 로컬 P0 전부: A1~A5, B1~B4, C1~C7 | 로컬에서 데모 시나리오 1-2가 처음부터 끝까지 됨, pytest 통과 |
| 12/20 (D-1) | AWS P0: I1~I9 배포, P1 중 I11(SNS)·I10(Worker 스케일링) 우선 | ALB 주소로 데모 시나리오, 침해 가정 테스트 결과 저장 |
| 12/21 (D-day) | 캡처 정리, P1 나머지, 보고서 재료(WORKLOG → 보고서), 리허설, 끝나면 `down.sh` | 7절 캡처 목록 다 체크 |

시간이 모자라면 버리는 순서: P2 전부 → P1-A6(임베딩) → P1-I13(KMS) → P1-I12(알람) → P1-B5. **P0와 침해 가정 테스트는 버리지 않는다.**

---

## 7. 보고서 캡처 체크리스트

이미 있음: `docs/evidence/API_신청.png`(승인), `API_alio_test.png`(첫 호출), `trouble_shooting/API_ERROR.png`(고용24 차단).

- [ ] `parse.py` 전처리 전/후 원문(`\r\n`, `0 ` → `•`)
- [ ] 자격증 추출 괄호 전처리 전/후(통신기사·산업기사 섞임 → 13개)
- [ ] sn=307319 `required_docs` 출력
- [ ] PAGE_SIZE 3 vs 100 호출 수 비교
- [ ] **DB 빈 상태 첫 수집 vs 두 번째 수집의 `detail_calls`** (한 번밖에 못 찍음)
- [ ] 같은 ingest 두 번 후 `COUNT(*)` 동일 (멱등성)
- [ ] 추천 목록에서 시설미화원 공고가 아래로 내려간 화면
- [ ] 웹 화면 4장: 추천 목록, 공고 상세(출처·링크 보이게), 체크리스트, 서류 금고
- [ ] VPC·서브넷·라우트 테이블·Peering 콘솔 화면, 리소스 맵
- [ ] ALB 대상 그룹 healthy 2개, 인스턴스 1대 종료 후 ASG 자동 복구
- [ ] 침해 가정 테스트 1~5 터미널 출력
- [ ] DLQ 이동(maxReceiveCount 3)
- [ ] SNS 메일 수신
- [ ] Worker ASG 예약 작업으로 인스턴스 증가 (활동 기록)
- [ ] 비용 정리(`down.sh`) 후 콘솔
