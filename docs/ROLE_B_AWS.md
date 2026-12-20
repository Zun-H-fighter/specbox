# Role B AWS 구성 및 시연 체크리스트 (팀 검토용)

이 파일은 실제 구축 절차이며, 이 ZIP은 리소스를 생성하거나 권한을 변경하지 않습니다.
기존 공동 VPC/RDS/보안 그룹은 지정 관리자와 협의해야 합니다. AWS Academy Lab의 허용 권한 및 예산을 먼저 확인합니다.
공통 자원 이름은 팀 문서의 specbox-<vpc>-<역할>, 태그 Project=specbox, Owner=B 또는 common으로 통일합니다. RDS는 팀이 준비한 DB 호스트/전용 계정 및 신뢰할 수 있는 CA 파일 경로(B_DB_SSL_CA)를 설정하고 TLS 인증서/호스트 검증을 확인합니다.

## 1. S3 원본 버킷

- 팀에서 정한 `specbox-originals`를 사용하되 전역 이름 충돌 시 합의한 고유 접미사를 붙입니다.
- 공개 접근 차단, 기본 암호화 설정. 원본은 {user_id}/{document_id}.{확장자}.
- Service 역할은 필요한 PutObject만, 서류 삭제가 필요한 경우 합의한 DeleteObject만 추가합니다. GetObject 권한은 주지 않습니다.
- Processing 역할은 필요한 원본 GetObject와 KMS 복호화 권한만 설정합니다. 원본 읽기는 Processing Gateway Endpoint와 해당 역할을 **둘 다** 통과해야 합니다. 미리보기/원본 다운로드 API는 만들지 않습니다.
- Processing VPC의 S3 Gateway Endpoint를 생성하고 Worker가 연결된 라우팅 테이블에 연결합니다.
- 아래는 실제 버킷 정책 전체가 아니라 읽기 차단 **추가 검토용 예시**입니다. 기존 정책/역할 권한을 검토한 뒤 정확한 값을 입력합니다. 쓰기에는 적용하지 않으며 읽기를 허용하는 권한은 별도로 필요합니다. 운영 버킷에 그대로 붙이지 않습니다. 잘못된 Endpoint/Role ARN은 정상 읽기까지 차단할 수 있습니다.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "RejectOriginalReadOutsideProcessingEndpoint",
      "Effect": "Deny",
      "Principal": "*",
      "Action": ["s3:GetObject", "s3:GetObjectVersion"],
      "Resource": "arn:aws:s3:::REPLACE_ORIGINAL_BUCKET/*",
      "Condition": {"StringNotEquals": {"aws:SourceVpce": "REPLACE_PROCESSING_VPCE"}}
    },
    {
      "Sid": "RejectOriginalReadByOtherRoles",
      "Effect": "Deny",
      "Principal": "*",
      "Action": ["s3:GetObject", "s3:GetObjectVersion"],
      "Resource": "arn:aws:s3:::REPLACE_ORIGINAL_BUCKET/*",
      "Condition": {"ArnNotEquals": {"aws:PrincipalArn": "REPLACE_PROCESSING_ROLE_ARN"}}
    }
  ]
}
```

두 Deny를 분리해 각 조건 위반 시 읽기를 차단합니다. 공용 LabRole 하나만 쓸 수 있다면 역할 기반 분리가 불가능한 조건을 팀 문서에 기록하고 보안 검증 목표를 합의합니다. Endpoint 경유 조건 및 최소 권한을 실제 Lab의 제약 아래 검증합니다.

## 2. KMS/SNS

- 원본 버킷에 SSE-KMS 설정. 환경변수 B_S3_ENCRYPTION=aws:kms, 필요 시 B_KMS_KEY_ID.
- 사용한 키 정책 및 주체 권한을 검토합니다. 단일 PutObject 암호화에 필요한 KMS 권한과 GetObject 복호화 권한은 역할에 맞춰 분리합니다. AWS Academy에서 지원하지 않을 경우 팀 명세에 따라 SSE-S3(AES256)로 변경하고 한계를 기록합니다.
- SNS 시연 토픽을 만들고 이메일 구독 승인. NOTIFY_MODE=sns, B_SNS_TOPIC_ARN, B_ALLOW_DEMO_SNS=1. SNS Publish 권한은 Worker에만 부여합니다.
- 공용 토픽은 테스트 이메일 전용입니다. 실제 사용자별 구독/발송 동의는 별도 공동 설계 대상입니다.

## 3. SQS/DLQ

- A와 공동으로 큐 유형과 ARN을 확정. 표준 큐라면 표준 DLQ를 사용하고 같은 계정/리전에 생성합니다.
- Source queue의 redrive policy에 DLQ ARN, maximum receives=3을 설정합니다. 메시지 본문의 attempt 값을 올리는 것이 아니라 SQS 수신 횟수로 redrive가 결정됩니다.
- Service(발행): 필요한 큐의 SendMessage.
- Processing(소비): 필요한 큐의 ReceiveMessage, DeleteMessage, ChangeMessageVisibility 등. 실제 공유 Worker는 job_type 키로 한 번만 분기합니다.
- Lab에서 SQS Interface Endpoint가 허용되는지 팀원과 테스트. 실패 시 팀 문서의 NAT 대안을 공동 결정합니다.
- 공유 Worker는 docs/ROLE_B_RUN.md의 B dispatch 연결을 사용합니다. 독립 B poller는 B 전용 테스트 큐에서만 B_QUEUE_IS_B_ONLY=1로 실행합니다.
- Worker visibility timeout 120초 예시, 실제 처리량에 맞게 조정. 긴 작업 중 lease 만료로 중복 수신될 수 있으므로 작업 시간에 맞춰 팀원이 연장 정책을 적용해야 합니다.
- B 전용 시연 큐에서 의도적 실패 브랜치 B_ALLOW_DEMO_FAILURE=1, `python -m scripts.role_b_job process_document --demo-fail --enqueue`를 1회 실행. Worker가 예외에서 메시지를 삭제하지 않고 수신 3회 이후 DLQ로 이동하는지 확인합니다. 데모 종료 후 실패 옵션 해제.
- 09:00 KST (00:00 UTC) 시점에 스케줄러가 send_notifications를 발행. requested_at은 실제 UTC 발행 시각, attempt는 1. 오래 지연된 과거 날짜 알림은 MVP에서 자동 재발송하지 않습니다.

## 4. 시연 검증표 (실제 실행 후 증거 기록)

| 테스트 | 기대 결과 | 캡처할 것 |
|---|---|---|
| Service에서 가상 서류 업로드 | 성공 | UI, 객체 키 및 암호화 표시 |
| Service에서 동일 원본 읽기 요청 | AccessDenied | Service 역할 확인, 실패 화면 |
| Processing에서 지정 Endpoint로 같은 원본 읽기 | 성공 | 역할, 라우팅/Endpoint 설정 및 작업 성공 로그 |
| SNS 시연 발송 | 메일 수신 | 토픽 구독 상태 및 테스트 이메일 |
| 같은 알림 재계산/재발송 | 추가 예약/정상 재발송 없음 | notifications 테이블의 dedup_key와 sent_at 및 콘솔 로그 |
| B 전용 테스트 큐의 실패 작업 | 3회 수신 후 DLQ | redrive 설정, Worker 로그, DLQ 메시지 |
| Web 침해 가정 DB 접속 차단 | 직접 연결 불가(합의된 구조에서만) | Web/API/Worker 분리 및 SG 구성, 실패 로그 |

**공통 명세 확인 필요:** 팀 역할 문서는 Web/API와 Worker가 RDS:3306을 사용할 수 있다고 명시하는 동시에 침해된 Web의 DB 접속 차단을 요구합니다. 현재 로컬 FastAPI 서버는 DB를 직접 사용하므로 동일 서버의 RDS 접속을 막았다고 시연할 수 없습니다. 외부 Web과 내부 API/Processing을 분리하고 Web에 DB 호스트/자격증명/DB SG 접근 권한을 부여하지 않는 등 실제 공통 배포 구조를 팀원과 확정해야 합니다. 지정 공동 인프라 관리자가 설정을 변경하고 검증합니다. 앱 코드만으로 방화벽 검증을 대체하지 않습니다.
이 가이드는 정책을 실행한 것이 아니며 실제 계정에서 검증해야 합니다. 테스트용 가상 파일만 사용합니다.

## AWS 공식 참고 자료

- S3 Endpoint 정책: https://docs.aws.amazon.com/AmazonS3/latest/userguide/example-bucket-policies-vpc-endpoint.html
- Gateway Endpoint: https://docs.aws.amazon.com/vpc/latest/privatelink/vpc-endpoints-s3.html
- SSE-KMS: https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingKMSEncryption.html
- SQS DLQ: https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html
- DLQ 콘솔 구성: https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-configure-dead-letter-queue.html
