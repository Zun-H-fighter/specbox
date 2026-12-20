# Role B v2 실행 및 팀 연동 가이드

기준: 팀 문서 「스펙박스 역할 분담과 데이터 양식」(2026-11-06) 및 ROLE_B.md. 원본 A/공유 파일 11개는 수정하지 않는다.

## 1. 적용 (Windows PowerShell)

이 패키지는 원본 저장소에 없던 B 전용 파일만 담은 완전한 추가용 ZIP이다. 이전 B ZIP을 적용했다면 B 파일만 바뀐다. 직접 수정한 파일이 있다면 먼저 백업/비교한다.
ZIP을 다운로드하여 예시로 `$HOME\Downloads\specbox-role-b-v2.zip` 경로에 두고, 저장소에서 실행한다.
처음 적용 시에는 -Force 없이, 이전 B 파일을 적용했고 별도 수정이 없을 때만 -Force를 사용한다.

```powershell
cd $HOME\projects\specbox
git branch --show-current
# 처음 적용할 때:
Expand-Archive -LiteralPath "$HOME\Downloads\specbox-role-b-v2.zip" -DestinationPath .
# 이전 B ZIP만 적용했고 직접 수정하지 않았다면 위 명령 대신:
# Expand-Archive -LiteralPath "$HOME\Downloads\specbox-role-b-v2.zip" -DestinationPath . -Force
git status --short
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-role-b.txt
```

기존 `.env`에서 다음 DB 설정을 확인한다(고용24 키는 B 개발에 불필요). 빈 DB 설정값도 코드에서 아래 로컬 기본값으로 처리한다.
**기존 .env를 통째로 덮어쓰지 않는다.** 

```dotenv
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=specbox
DB_USER=specbox
DB_PASSWORD=specbox-local
STORAGE_MODE=local
LOCAL_STORAGE_DIR=.storage
B_DEMO_MODE=1
B_DEMO_USER_EMAIL=role-b-demo@example.invalid
NOTIFY_MODE=console
B_DOCUMENT_JOB_MODE=local
```

Docker Desktop이 실행 중일 때:
```powershell
docker compose up -d db
docker compose ps
docker compose exec db mysql -uspecbox -pspecbox-local specbox -e "SHOW TABLES;"
python -m unittest discover -s tests -v
$env:B_TEST_MYSQL="1"
python -m unittest discover -s tests -v
Remove-Item Env:B_TEST_MYSQL
python -m scripts.seed_role_b
python -m uvicorn app.role_b:app --reload --host 127.0.0.1 --port 8000
```

DB가 완전히 초기화될 때까지 잠시 기다려야 할 수 있다. 이미 포트 8000이 사용 중이면 8001로 바꾸고 아래 주소도 8001로 접속한다.
URL: http://127.0.0.1:8000/role-b (지원 관리), /vault (서류 금고), /role-b/notifications (알림), /docs (API), /health (서버 확인).

시연용 데이터는 가상 사용자 1명과 sample 공고 2개만 만들며 재실행해도 중복 생성되지 않는다.
마감일은 최초 샘플 생성 시 오늘+3일 또는 +7일이다. 이후 재사용 시 날짜가 지난 경우 별도의 새 샘플 공고를 만들어 테스트한다.
실제 개인정보, 주민등록번호, 실물 증명서는 업로드하지 않는다.

## 2. 확인할 시나리오

1. 지원 관리에서 샘플 공고 → 지원 건으로 등록 → 7개 요구 서류 / 마감 알림 2개 확인 (최초 생성일 기준).
2. 서류 금고에서 가상의 PDF 또는 TXT 파일을 업로드한다. 테스트 파일은 PowerShell에서 `"SpecBox fake document" | Set-Content demo.txt`로 만들 수 있다.
3. 이력서 파일을 올리면 ready, 졸업예정증명서의 발급일을 마감일 기준 3개월보다 오래 전으로 설정하면 reissue_needed, 최근 날짜로 수정하면 ready.
4. TOEIC 시험 종류를 선택해 점수 600과 마감일 이후 만료일을 설정하면 retest_needed, 800으로 수정하면 ready. OPIc IM2 또는 TOEIC Speaking IM3도 OR 조건으로 판정.
5. 포트폴리오에 URL 등록, 자격증 제목에 정보처리기사 입력, 기타 항목 직접 체크.
6. 서류를 삭제할 때 활성 지원 건의 체크리스트가 재계산되는지 확인.
7. 여러 번 재계산해도 동일 알림이 중복 예약되지 않는지 확인.
8. 현재 서버 터미널과 별개의 PowerShell에서 가상환경 활성화 후:
```powershell
python -m worker.notify
# 오늘 09:00 이전인 경우 시연 옵션
python -m worker.notify --force
python -m worker.notify --force
```
force는 날짜가 오늘인 예약만 발송하며 시간 제한을 무시한다. 두 번째 실행은 이미 발송된 건을 건너뛴다.
9. 두 번째 샘플 「조건 직접 설정 연습」 지원 등록 후 성적증명서 최근 3개월, TOEIC 700, OPIc IM2 / TOEIC Speaking IM3, 자격증 이름을 직접 설정한다. 빈칸으로 저장하면 해당 조건을 제거한다. 다시 계산해도 조건이 유지되는지 확인한다. 공식 조건이 이미 있는 첫 번째 샘플의 해당 항목에는 편집 폼이 나타나지 않는다.
10. 재발급 필요 상태의 항목에서 자동 예약된 날짜를 내일~마감 전일 사이로 변경한다. 모든 재발급 알림은 지원 건 단위로 하나의 날짜로 관리한다.
11. Processing Worker 로컬 확인: 업로드한 문서와 소유자의 DB ID를 확인한 후 실제 값으로 아래 명령을 실행한다.
```powershell
python -m scripts.role_b_job process_document --user-id 1 --document-id 1 --run
python -m scripts.role_b_job send_notifications
```
첫 명령은 원본을 검증하고 활성 체크리스트를 갱신한다. 두 번째는 팀 규격 메시지 JSON을 출력한다(발송하지 않음). ID는 시연 DB의 실제 값으로 바꿔야 한다.

## 3. 기존 A 코드와의 통합

이번 패키지는 원본 `app/main.py`, `collector/`, `db/schema.sql`, `requirements.txt`, `docker-compose.yml`, `.env.example`, 기존 문서 전부를 변경하지 않는다. A 추천/수집 코드를 실행하거나 호출하지도 않는다. B의 목록은 공고 원본을 읽기만 하는 테스트용이며 추천 구현이 아니다.

팀원과 통합할 때 공용 main.py 담당자가 합의 후 직접 다음 두 줄을 추가한다:

```python
from app.role_b import router as role_b_router
app.include_router(role_b_router)
```

A의 기존 `/postings/{id}` 상세에서 B의 `/role-b/postings/{id}`로 링크하거나, 체크리스트 UI를 공용 템플릿에 통합하도록 합의한다.
A의 공유 Worker에서 메시지를 한 번 수신하여 `job_type`으로 A/B 작업을 분기한다. B 분기 구현은 다음과 같다:

```python
from app.role_b_jobs import parse_job, B_JOB_TYPES
from worker.role_b_sqs import dispatch_b_job

job = parse_job(message["Body"])
if job["job_type"] in B_JOB_TYPES:
    dispatch_b_job(job)  # 성공한 경우에만 공통 Worker에서 SQS 메시지 삭제
# A 작업 분기는 A 담당자가 연결
```

공용 Worker에는 A 담당자가 이 분기를 통합한다. 공용 큐에 독립 B poller를 동시에 붙이지 않는다.
SQS 메시지 예시는 팀 문서와 동일한 4개 키를 사용한다:
```json
{"job_type":"process_document","payload":{"user_id":1,"document_id":2},"requested_at":"2026-12-19T00:00:00Z","attempt":1}
```
`process_document`의 payload 상세는 팀 문서에 없어서 위와 같이 제안했다. 공유 Worker 통합 전에 팀원과 합의한다. 실제 재시도 횟수는 SQS의 ApproximateReceiveCount로 확인한다.
기존 `/vault` 경로가 있다면 라우팅 충돌을 사전에 정리한다.
로컬 모드에서는 서버를 127.0.0.1에만 bind한다. 실제 배포 전 팀의 인증 함수로 `current_user` 의존성을 교체하고 `B_DEMO_MODE=0`으로 설정해야 한다. 인증/인가와 CSRF를 검토하지 않고 외부 공개하지 않는다.

## 4. AWS 준비

자세한 구성 및 시연 체크리스트는 ROLE_B_AWS.md 참고.

별도 AWS 실습 계정에서 팀과 합의한 자원만 사용한다. 이 ZIP은 실제 AWS 자원을 생성하지 않는다.
B의 저장/발송/큐 처리 코드에는 AWS 연동 분기가 포함되어 있다.

```dotenv
STORAGE_MODE=s3
B_S3_BUCKET=팀에서-생성한-원본-버킷
B_S3_ENCRYPTION=aws:kms
B_KMS_KEY_ID=
AWS_DEFAULT_REGION=ap-northeast-2
NOTIFY_MODE=sns
B_SNS_TOPIC_ARN=
B_ALLOW_DEMO_SNS=1
B_SQS_QUEUE_URL=
B_DOCUMENT_JOB_MODE=sqs
B_QUEUE_IS_B_ONLY=0
B_ALLOW_DEMO_FAILURE=0
```

- S3: 팀의 Service 역할에는 원본 PutObject와 필요 시 DeleteObject만 허용하고 GetObject는 허용하지 않도록 설정한다. KMS 사용 시 필요한 암호화 권한과 Processing의 복호화 권한을 키 정책/역할에 맞춰 검토한다. Processing은 지정된 S3 Gateway Endpoint 조건으로 원본 읽기를 검증한다. SSE-KMS가 불가능하면 팀 지침에 따라 AES256(SSE-S3)을 명시적으로 선택 후 기록한다. 버킷 정책/엔드포인트는 실제 역할 ARN, VPC Endpoint ID, 버킷명을 확인한 후 설정해야 한다.
- SNS: 전용 시연 토픽에 팀원 테스트 이메일만 구독시키고 이메일의 확인 링크를 수락한다. 공용 토픽에 실제 개인 정보/서류를 보내지 않는다.
- SQS: 표준 메인 큐와 표준 DLQ를 구성하고 redrive의 maxReceiveCount=3을 설정한다. Worker IAM 권한은 지정 큐 ReceiveMessage/DeleteMessage 및 필요한 발송 권한만 부여한다.
- Worker: 공유 큐에서는 위의 B dispatcher를 연결한다. B 전용 실습 큐를 사용할 때만 `B_QUEUE_IS_B_ONLY=1`을 설정하고 `python -m worker.role_b_sqs`를 사용한다. 09:00 KST에 팀 스케줄이 `job_type=send_notifications` 메시지를 보낸다. DLQ 시연은 별도의 테스트 큐에서 `B_ALLOW_DEMO_FAILURE=1`로 설정한 Worker에서만 한다:
```powershell
python -m scripts.role_b_job send_notifications --enqueue
python -m scripts.role_b_job process_document --demo-fail --enqueue
```
업로드 성공 후 DB가 커밋되면 B_DOCUMENT_JOB_MODE=sqs에서 문서 작업을 발행한다. 발행이 실패하면 문서는 남고 금고의 재처리 요청을 통해 다시 발행할 수 있다. DB와 SQS가 동일 트랜잭션은 아니므로 자동 전달 보장은 하지 않는다.
- Web에서 업로드 성공/다운로드 차단, Processing에서 원본 읽기 성공, 침해 가정 DB 접근 차단은 실제 네트워크와 권한에서 팀원과 함께 검증한다. 로컬 앱은 DB에 직접 연결하므로 이 테스트는 AWS 구조를 따로 적용해야 한다.

## 5. 설계 선택과 제한 사항

- 공유 DB 스키마에 시험 종류 컬럼이 없어 제목의 [시험명] 접두사로 저장했다. 시험 종류 컬럼을 별도 도입하려면 팀원 승인 필요. 토익스피킹 최하위 NM/NL은 YBM의 결합 등급을 수용한다. OPIc 순서는 팀 가이드를 적용했다(전체 등급표 확인은 추가 필요). YBM 공식 참고: https://www.toeicswt.co.kr/common/template/viewContents.php?contentsCode=82
- 발급/만료일을 확인할 수 없는 서류는 해당 날짜 규칙을 충족한다고 단정하지 않는다. 어학 만료일은 필수.
- 서류 수정은 메타데이터 수정이며, 원본 교체는 새 파일 등록 후 이전 항목을 삭제한다. DB와 객체 저장소가 서로 다른 트랜잭션이므로 실패 시 수동 정리 로그를 확인해야 한다. 내용 검사/OCR/악성 파일 검사 미포함(가상 파일 전용).
- 마감·재발급·재응시 알림은 자동 예약한다. 재발급 알림 날짜는 내일~마감 전일 사이에서 사용자 변경 가능하다. 실제 기관에 재발급 신청하거나 시험을 예약하지는 않는다.
- 공식 공고 rule이 {}인 경우만 checklist_items.rule을 사용자별로 수정한다. postings.required_docs는 수정하지 않는다. 같은 종류의 여러 항목은 원본 규칙 일치 우선, 남은 빈 조건은 기존 ID 순서로 연결한다. 안정적인 요구서류 ID가 없으므로 A가 공고 구조를 크게 바꾸면 사용자 조건을 다시 확인해야 한다.
- process_document는 Processing에서 원본 존재/용량/소유자 경로를 확인한 후 활성 체크리스트를 재계산한다. 파일의 진위, OCR, 내용 해석을 하지 않는다. 링크는 외부 URL을 가져오지 않는다.
- 발송 시각은 UTC로 기록하며 알림 화면에서는 KST로 변환한다.
- UNIQUE dedup_key + DB 잠금으로 중복 예약/동시 발송을 줄인다. SNS 호출 성공 직후 DB 커밋이 실패하면 중복 발송 가능하므로 정확히 한 번 전달은 보장하지 않는다. 오늘 날짜 알림만 발송하며 지난 예약의 재발송은 하지 않는다.
- 단일 시연 사용자 방식이고 실제 로그인은 구현하지 않는다. 원본 읽기/다운로드 API는 의도적으로 만들지 않는다.
- 검사 결과: 순수 로직 및 로컬 파일, SQS 메시지 분기 단위 테스트 및 DB 모의 웹 테스트 29개 통과. Jinja 템플릿 컴파일과 FastAPI /health, OpenAPI, 조건 수정/차단 경로를 검증했다. MySQL 통합 테스트 2개는 Docker/MySQL 부재로 실행하지 못했다. 실제 AWS 종단간 실행도 검증하지 못했다. opt-in MySQL 통합 테스트와 위 시연 절차로 사용자 Windows에서 검증 필요.

## 6. 파일과 역할

- app/role_b.py: 독립 테스트 앱 / 통합용 라우터
- app/role_b_db.py, app/role_b_config.py: DB 및 환경설정
- app/checklist.py: B-1~B-7
- worker/notify.py: B-8~B-10
- app/storage.py: B-11~B-12
- app/role_b_jobs.py: 합의된 SQS 메시지 규격/발행
- worker/role_b_sqs.py: 공용 Worker용 B dispatcher 및 B 전용 큐 poller
- worker/role_b_document.py: Processing 전용 원본 검증 및 체크리스트 갱신
- scripts/role_b_job.py: 메시지 생성/로컬 처리/SQS 발행
- docs/ROLE_B_AWS.md: AWS 구성 및 시연 체크리스트
- app/role_b_templates/: B 전용 화면
- scripts/seed_role_b.py: 명시적 샘플 DB 초기화
- tests/test_role_b*.py, tests/test_checklist.py: 테스트
- requirements-role-b.txt: 기존 requirements.txt를 참조하고 multipart, 웹 테스트용 httpx, MySQL 8 인증 방식 지원용 PyMySQL[rsa] 추가
