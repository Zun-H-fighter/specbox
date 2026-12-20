# CLAUDE.md — 스펙박스(SpecBox) 작업 규칙

이 파일은 Claude Code가 이 레포에서 일할 때 지키는 규칙이다. **무엇을 만들지는 `docs/SPEC.md`**, **어떻게 일할지는 이 파일**을 따른다. 둘이 충돌하면 SPEC이 이긴다.

## 0. 상황 요약 (먼저 읽기)

- 전북대 「클라우드컴퓨팅응용」 2인 팀 기말 프로젝트. 팀원: 최준혁(A, 이 레포 주인), 이대복(B).
- **마감: 2026-12-21.** 남은 시간이 3일이라 SPEC의 우선순위(P0 → P1 → P2)를 엄격히 따른다. P0가 끝나기 전에 P1을 시작하지 않는다.
- 평가 기준(교수님): ① 쓰는 AWS 기능마다 이유가 명확할 것 ② 상황별 패턴으로 쓸 것 ③ **최종 완성도가 가장 중요** ④ 서비스 품질도 본다.
- 그래서 "기능 많이"보다 **"돌아가는 데모 + 각 AWS 구성의 근거 + 검증 증거(캡처·로그)"**가 목표다.

## 1. 언어와 톤

- 문서, 커밋 메시지, 코드 주석, 사용자에게 하는 보고는 **한국어**. 식별자(변수·함수·DB 컬럼·JSON 키)는 영어 `snake_case`.
- 사용자에게 보고할 때는 짧게: 무엇을 했고, 어떻게 확인했고, 사람이 해야 할 일(콘솔 작업·캡처)이 뭔지.
- 모르는 것, 확인 못 한 것은 그렇다고 쓴다. 추측을 사실처럼 쓰지 않는다(특히 AWS Academy 랩에서 되는지 여부).

## 2. 레포 구조와 실행

```
app/          웹 (FastAPI + Jinja2) — Service VPC의 Web ASG에서 실행
collector/    공고 수집 — parse.py(순수 함수), fetch.py(API 호출, Service VPC)
worker/       SQS 작업 처리 — Processing VPC의 Worker ASG에서 실행
db/schema.sql DB 스키마 (유일한 기준)
infra/        AWS CLI 스크립트, user-data, 정책 JSON
tests/        pytest
samples/      API 응답 원문 (파서 테스트 입력, 지우지 말 것)
docs/         SPEC.md, ROLE_B.md, WORKLOG.md, evidence/(캡처)
```

로컬 실행:
```bash
source .venv/bin/activate              # 안 켜면 pymysql 없음·.env 못 읽음 에러가 난다 (실제로 겪음)
docker compose up -d db                 # 스키마 바꾼 뒤엔 down -v 후 up
uvicorn app.main:app --reload --port 8000
python -m worker.main --once            # 큐에 쌓인 작업 한 번 처리
python -m collector.fetch               # 공고 수집 (DATA_GO_KR_KEY 필요)
pytest -q
```

모드 스위치(`.env`): `STORAGE_MODE=local|s3`, `QUEUE_MODE=local|sqs`, `NOTIFY_MODE=console|sns`. **로컬에서 전부 돌아가야 하고, AWS에서는 값만 바꿔서 같은 코드가 돈다.** AWS 전용 코드 경로를 따로 만들지 않는다.

## 3. 반드시 지킬 것 (보안·법·데이터)

- **비밀값은 `.env`에만.** API 키, DB 비밀번호, AWS 랩 자격증명(`aws_access_key_id`, `aws_session_token`)을 코드·커밋·로그·문서에 쓰지 않는다. `.env.example`에는 키 이름만. AWS에서는 SSM Parameter Store(SecureString)에서 읽는다.
- 로그·예외 메시지에 요청 URL을 찍을 때는 `serviceKey`를 `***`로 가린다(`r.url`을 그대로 찍지 말 것).
- **주민등록번호는 어떤 테이블·파일에도 저장하지 않는다.** 데모 서류는 가짜만 쓴다.
- 공고 데이터는 공공데이터포털 「공공기관 채용정보 조회서비스」만 쓴다. 사람인·잡플래닛·고용24 웹 화면 **크롤링 금지**(DB권 판례 때문에 일부러 피함).
- 공고 상세 화면에는 출처 문구와 원문 링크를 반드시 둔다(SPEC 참고).
- 공공 API 하루 한도: 목록 1,000 / 상세 1,000건. 테스트로 호출을 낭비하지 말고 `samples/*.json`으로 먼저 검증한다.

## 4. AWS Academy Learner Lab 제약 (어기면 안 돌아감)

- 리전 `us-east-1`만. AZ는 `us-east-1a`, `us-east-1b`.
- **AWS 명령은 `AWS_PROFILE=specbox`로만 실행한다. `default` 프로필은 사용자의 개인 계정이라 절대 쓰지 않는다.** 모든 `infra/` 스크립트는 시작 시 `voclabs` 역할인지 확인하고 아니면 종료한다 — 맨 위에서 `source "$(dirname "${BASH_SOURCE[0]}")/common.sh"` 한 줄로 걸고(새 스크립트도 예외 없음), `tests/test_infra_guard.py`가 이를 검사한다.
- IAM 역할·정책·사용자를 **새로 만들 수 없다.** EC2에는 `LabInstanceProfile`(역할 `LabRole`)만 붙인다. 코드에서 IAM 생성 API를 부르지 않는다.
- 리전당 EC2 최대 9대. RDS Multi-AZ 불가. 세션이 끝나면 자격증명이 바뀐다(4시간마다 갱신).
- 랩 예산이 한정돼 있다. NAT GW, ALB, RDS, Interface Endpoint는 시간당 과금이라 **안 쓸 때는 지우거나 멈추는 스크립트**(`infra/down.sh`)를 같이 만든다.
- 콘솔에서 사람이 직접 해야 하는 일(랩 시작, 자격증명 복사, SNS 구독 확인 메일 클릭 등)은 직접 하려 하지 말고 **사용자에게 단계로 안내**한다.
- 인프라는 `infra/`의 AWS CLI 스크립트로 만든다. 스크립트는 리소스 ID를 `infra/state.env`(git 제외)에 기록하고, 다시 돌려도 이미 있으면 건너뛰게 짠다.

## 5. 아키텍처 원칙 (바꾸지 말 것)

- VPC 3개: Service `10.10.0.0/16`, Processing `10.20.0.0/16`, Data `10.30.0.0/16`.
- Peering은 **Service–Data, Processing–Data 두 개뿐.** Peering은 전이되지 않으므로 Service↔Processing 경로는 없다. 이게 설계 의도다. Transit Gateway·Shared VPC는 쓰지 않는다(근거가 약해서 뺐다).
- Processing VPC에는 **NAT가 없다.** S3 Gateway Endpoint + SQS(필요하면 SNS) Interface Endpoint로만 AWS에 닿는다. Worker 패키지는 AMI에 미리 굽는다.
- 수집기는 Service VPC에 있지만 **DB 접근 권한이 없다**(`sg-rds`에 수집기 SG를 넣지 않음). 수집기는 원문을 S3에 쓰고 SQS에 작업만 넣는다. DB 저장은 Worker가 한다.
- 원본 서류 버킷: 쓰기는 Service 엔드포인트로만, 읽기는 Processing 엔드포인트로만(`aws:SourceVpce` 조건).
- 새 AWS 서비스를 추가하고 싶으면 먼저 SPEC의 "근거" 열에 이유를 한 줄로 쓸 수 있는지 본다. 못 쓰면 추가하지 않는다.

## 6. 코드 규칙

- 파이썬 3.11+, 타입 힌트 사용. 새 의존성은 꼭 필요할 때만 `requirements.txt`에 추가하고 WORKLOG에 이유를 적는다.
- 파싱·판정 로직은 **DB 없이 돌아가는 순수 함수**로 두고 pytest로 검증한다(`collector/parse.py`, `app/checklist.py`의 `judge_item` 등).
- DB는 pymysql, 플레이스홀더 `%s`, 값은 항상 파라미터로 넘긴다(SQL 문자열에 값 직접 넣기 금지). 컬럼 이름처럼 코드가 정한 식별자만 f-string 허용.
- 멱등성: 공고는 `UNIQUE(source, source_id)` + upsert, 알림은 `dedup_key` UNIQUE. **같은 작업을 두 번 돌려도 결과가 같아야 한다.**
- SQS 작업은 실패하면 예외를 던져서 재시도·DLQ로 가게 한다. 예외를 삼키고 성공 처리하지 않는다.
- 스키마를 바꾸면 `db/schema.sql`과 `docs/SPEC.md`의 데이터 계약 절을 **같은 커밋에서** 고친다.

## 7. Git 규칙

- `main`에 직접 커밋하지 않는다. 작업 브랜치: A 쪽은 `feat/collector`(이미 있음), 웹·워커·인프라는 `feat/<주제>`.
- **커밋은 SPEC의 작업 ID 단위로 작게.** 메시지 형식: `[P0-A3] 증분 수집 upsert 구현` (한국어).
- 커밋 전에 `pytest -q` 통과, `git diff`로 `.env`·자격증명이 안 들어갔는지 확인.
- 팀원(B, 이대복) 브랜치 `feat/vault`가 원격에 있으면 B 영역(서류 금고·체크리스트·알림)은 **먼저 그 브랜치를 확인**하고, 덮어쓰지 말고 이어서 작업한다. B 영역을 대신 구현했다면 WORKLOG에 "B 대행"이라고 표시해 사용자가 팀원에게 알릴 수 있게 한다.
- push·PR 생성은 사용자가 요청할 때만.

## 8. 작업 기록과 보고서 증거 (중요)

보고서·발표용 증거는 **지나면 다시 못 찍는 것**이 많다(예: DB를 비운 상태의 첫 수집, 침해 가정 테스트의 AccessDenied 화면). 그래서:

- 작업 하나를 끝낼 때마다 `docs/WORKLOG.md`에 아래 형식으로 추가한다.
  ```
  ## 2026-12-19 [P0-A3] 증분 수집 upsert
  - 한 일 / 왜 이렇게 했나 (보고서에 그대로 옮길 수 있게 2~4줄)
  - 확인 방법: 실행한 명령과 결과 요약
  - [ ] 캡처: (사람이 찍어야 할 화면 — 무엇을, 어떤 상태에서)
  ```
- 캡처가 필요한 순간이 오면 **작업을 진행하기 전에** 사용자에게 먼저 알린다("지금 DB 비운 상태니까 이 명령 실행 화면 캡처하세요").
- 명령 출력으로 증거가 되는 것은 `docs/evidence/logs/<작업ID>.txt`로 저장한다(키·비밀번호는 가린 뒤).
- 트러블슈팅(에러 → 원인 → 해결)은 WORKLOG에 따로 `### 트러블슈팅` 소제목으로 남긴다. 보고서의 트러블슈팅 절 재료다.

## 9. 막혔을 때

- 랩에서 어떤 기능이 안 되면(예: SQS Interface Endpoint, SSM 접속) 30분 이상 붙잡지 말고 SPEC의 대체안으로 가고, 안 된 사실과 대체안을 WORKLOG에 기록한다. 안 된 것도 보고서 재료다.
- 요구사항이 애매하면 SPEC의 "결정 사항"을 먼저 보고, 거기에도 없으면 가장 단순한 쪽을 고른 뒤 WORKLOG에 "가정:"으로 남긴다. 되돌리기 어려운 결정(리소스 삭제, 스키마 대폭 변경, 팀원 코드 덮어쓰기)만 사용자에게 묻는다.
