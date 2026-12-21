# Role B 최신 통합 실행 가이드

기준: 팀원 제공 `specbox-feat-collector(1).zip` (GitHub ZIP 기준 커밋 7f75d2397056cb53621c509c121511e8a513387f).
팀원이 완성한 공통 UI, 사용자 선택, 체크리스트 추가/제외/진행률을 유지한다. B 자격증 판정은 구형 name과 any_of_names 모두 같은 방향으로 대조한다.
`app/role_b_templates/posting.html`은 파일은 남아 있지만 렌더링하지 않는다.

## Windows: 기존 최신 프로젝트 폴더에 변경 파일 ZIP 적용

1. 현재 작업 폴더를 백업한다. **최신 팀 ZIP 기준**의 루트(README.md, app, db가 있는 폴더)에 변경 파일 ZIP만 압축 해제한다. 예전 A+B ZIP에 적용하지 않는다.
2. 기존 `.env`, `.venv`, `.storage`, Docker DB 볼륨을 덮어쓰거나 삭제하지 않는다.
3. `.env`를 확인한다. 이미 발급한 API 키와 DB 인증 정보는 유지한다. 로컬 시연 설정 예시는 아래와 같다. AWS 키를 소스 코드에 쓰지 않는다.

```dotenv
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=specbox
DB_USER=specbox
DB_PASSWORD=specbox-local
STORAGE_MODE=local
STORAGE_ROOT=.storage
QUEUE_MODE=local
NOTIFY_MODE=console
AWS_DEFAULT_REGION=us-east-1
```

기존 B_* 설정과 공통 설정이 함께 있을 때 공통 설정이 우선한다. `B_DEMO_MODE`와 `B_DEMO_USER_EMAIL` 대신 친구의 `/users` 페이지를 사용한다.
`STORAGE_ROOT`는 originals 디렉터리의 부모다. 기존 같은 루트 아래의 `{user_id}/{document_id}.ext` 파일은 Worker 읽기 및 삭제에 한해 호환한다. 다른 위치에 있다면 팀원과 파일 위치를 확인한다.

프로젝트 루트에서 (Docker Desktop 실행 중):

```powershell
if (!(Test-Path .venv\Scripts\Activate.ps1)) { python -m venv .venv }
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
docker compose up -d db
python -m scripts.migrate_role_b
python -m scripts.seed
$env:B_TEST_MYSQL="1"
python -m pytest -q
Remove-Item Env:B_TEST_MYSQL
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

`migrate_role_b`는 processing_metadata 컬럼이 없는 기존 DB에만 nullable JSON 컬럼을 더한다. 기존 데이터는 삭제하지 않는다. 공동 RDS에는 팀 승인 후 관리자만 적용한다. 마이그레이션을 하지 않으면 검증만 하고 메타데이터는 기록하지 않는다.

서버 포트 충돌 시 8001로 바꾼다. 브라우저에서 `/users` → 데모 사용자 선택 → 공고 상세·지원 건·서류금고 확인.
기존 DB 데이터를 유지하려면 `--reset` 또는 `docker compose down -v`를 실행하지 않는다.

## 로컬 통합 테스트

- 공고를 지원 등록: /applications/{id}에서 필수/선택, 제외, 사용자 추가 및 진행률 검증.
- /vault → 새 서류 → 실제 유효한 테스트 PDF(가짜 개인정보만) 등록. 기존 체크리스트 자동 재계산 확인.
- 다른 터미널에서 아래 명령. 작업은 등록/정보 수정 후 공통 큐의 jobs.jsonl에 추가된다.

```powershell
.\.venv\Scripts\Activate.ps1
python -m worker.main --once
```

금고에 검증 완료, 바이트 크기, PDF 페이지 수 표시 확인. DB에서도 `SELECT id, processing_metadata FROM documents WHERE processing_metadata IS NOT NULL;`로 확인.
원본 읽기/검증은 Worker만 실행한다. PDF 서명만 있는 파일이나 암호로 잠긴 PDF는 실패한다. 실패한 로컬 작업은 큐에 남는다. 실제 PDF를 준비하고 큐 상태를 확인한 다음 재처리한다. 기존 큐를 통째로 삭제하지 않는다.

알림: 지원 건의 오늘(09:00 KST 이후) 발송 대상이 있을 때만 처리한다. 특정 지원 건의 시연은 실제 ID로 바꾸어 실행:

```powershell
python -m scripts.role_b_job send_notifications --application-id 13 --force --enqueue
python -m worker.main --once
```

`--force`는 09:00 시각 제한만 무시하며 날짜는 바꾸지 않는다. 발송할 알림이 없으면 0건이 정상이다.
`--run`은 직접 단일 작업을 실행하는 테스트 기능이다. 실제 AWS 원본은 Processing 서버에서만 읽는다.

## AWS 팀 통합

```dotenv
STORAGE_MODE=s3
ORIGINALS_BUCKET=팀에서-합의한-원본-버킷
QUEUE_MODE=sqs
SQS_QUEUE_URL=팀에서-합의한-SQS-URL
NOTIFY_MODE=sns
SNS_TOPIC_ARN=팀에서-합의한-토픽-ARN
B_ALLOW_DEMO_SNS=1
AWS_DEFAULT_REGION=us-east-1
```

웹/API는 원본 다운로드 기능을 제공하지 않는다. Processing에서는 `python -m worker.main`으로 공유 큐를 폴링한다.
기존 ingest_postings/recommend_batch 핸들러는 그대로 유지한다. 실패 작업은 삭제하지 않으며 SQS redrive maxReceiveCount=3으로 DLQ 이동 확인:
`python -m scripts.role_b_job fail_test --enqueue` (팀과 합의한 SQS 시연용 큐에서만).
KMS는 버킷 기본 암호화를 따른다. SNS 토픽은 공용 시연 이메일 전용이고 자동 발송에는 아래 스케줄러를 실행한다.
AWS 역할/Endpoint/SG/버킷 정책은 실제 랩에서 검증한다. 사용자 선택 쿠키는 비밀번호 없는 가상 데이터 시연용이며 운영용 인증이 아니다.

## 오전 9시 알림 자동화

별도 터미널에서 가상환경 활성화 후 `python -m scripts.role_b_scheduler`를 실행하고 켜 둔다.
이 프로세스는 한 대만 실행한다. 기존 팀 스케줄러가 이미 같은 작업을 발행한다면 중복 실행할 필요가 없다.
KST 매일 09:00부터 30초 안에 로컬은 send_due를 호출하고, SQS 모드에서는 send_notifications를 발행한다.
SQS 소비자는 Processing에서 `python -m worker.main`으로 별도 실행한다. 발행 실패 시 30초 뒤 재시도한다.
09시 이후 시작/재시작하면 당일 작업을 다시 실행할 수 있다. DB의 sent_at과 행 잠금으로 정상 발송된 행을 건너뛴다.
SNS 성공 직후 DB 기록 전에 장애가 나면 외부 메일이 중복될 가능성은 남는다.
당일 실행 이후 새로 등록된 당일 알림은 필요 시 `python -m scripts.role_b_job send_notifications --run`으로 확인한다.
실제 서류를 사용하지 않는다. B 입력란의 주민등록번호 형태 검사는 첨부 파일 내용이나 모든 변형을 검사하지 않는다.

## 검증 순서와 주의

- 새 작업 폴더에서 .env가 없으면 `if (!(Test-Path .env)) { Copy-Item .env.example .env }` 후 위 로컬 DB 값을 채운다.
- DB가 준비된 후 마이그레이션 → 시드 → pytest 순으로 실행한다. 빈 DB에서는 추천 테스트에 필요한 공고가 없다.
- 기존 Docker Compose 프로젝트/DB와 같은 이름과 저장 루트를 유지한다. 새 폴더에서 별도 DB 컨테이너를 시작하면 기존 3306 포트와 충돌할 수 있다.
- 최신 SPEC 5-5의 침해 가정 1·2·4는 Web 원본 읽기 거부, 수집기 DB 차단, Web에서 Processing으로 접근 차단이다. 정상 Web DB 연결은 유지한다.
