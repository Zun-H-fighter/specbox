#!/usr/bin/env bash
# P1-I13: 원본 서류 버킷 기본 암호화를 SSE-KMS(AWS 관리형 키 aws/s3)로 바꿔 보고, 업로드(Web)→읽기(Processing 프로브·Worker)가 그대로 되는지 확인한다.
#   infra/try-kms.sh            : 전환 + 시험. 하나라도 실패하면 SSE-S3(AES256)로 되돌리고 종료 코드 1.
#   infra/try-kms.sh --revert   : SSE-S3로 되돌림
# 근거: 원본 서류는 개인정보라 키 사용 이력(CloudTrail)과 키 단위 접근 통제를 얻으려는 시도다. 랩에서 안 되면 SSE-S3를 유지하고 기록한다(SPEC).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
B=$(aws s3api list-buckets --query "Buckets[?starts_with(Name, 'specbox-originals-')].Name | [0]" --output text)
[[ -n "$B" && "$B" != None ]] || { echo "❌ 원본 버킷 없음"; exit 1; }
enc() { aws s3api get-bucket-encryption --bucket "$B" --query 'ServerSideEncryptionConfiguration.Rules[0].ApplyServerSideEncryptionByDefault.[SSEAlgorithm,KMSMasterKeyID]' --output text; }
to_s3() { aws s3api put-bucket-encryption --bucket "$B" --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'; }
if [[ "${1:-}" == "--revert" ]]; then to_s3; echo "✅ SSE-S3로 되돌림: $(enc)"; exit 0; fi
echo "현재: $(enc)"
aws s3api put-bucket-encryption --bucket "$B" --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"aws:kms"},"BucketKeyEnabled":true}]}' || { echo "❌ KMS 설정 거부 → SSE-S3 유지"; exit 1; }
echo "전환 후: $(enc)"
fail() { echo "❌ $1 → SSE-S3로 되돌림"; to_s3; exit 1; }
echo "== 1) Web(Service 엔드포인트)에서 업로드"
out=$(bash "$INFRA_DIR/run-on.sh" specbox-web "echo kms-probe > /tmp/k.txt && aws s3api put-object --bucket $B --key _verify/kms-probe.txt --body /tmp/k.txt --query '[ServerSideEncryption,SSEKMSKeyId]' --output text" 2>&1) || true
echo "$out" | sed 's/[0-9]\{12\}/<account>/g' | tail -4
[[ "$out" == *aws:kms* ]] || fail "KMS로 업로드되지 않음"
# (같은 객체를 head-object로 읽으려 하면 원본 버킷 정책이 VPC 밖 읽기를 거부한다 — 의도된 동작이므로 1)의 put-object 응답(aws:kms + 키 ARN)을 암호화 증거로 쓴다)
echo "== 2) e2e: Web 업로드 → Worker(Processing 엔드포인트)가 읽고 처리"
bash "$INFRA_DIR/e2e.sh" > /tmp/claude-1000/s/755317129565/scratchpad/e2e-kms.log 2>&1 && echo "✅ e2e 통과" || { tail -8 /tmp/claude-1000/s/755317129565/scratchpad/e2e-kms.log; fail "e2e 실패"; }
echo "== 3) 침해 가정 테스트 재실행(프로브가 KMS 객체를 읽는지 포함)"
bash "$INFRA_DIR/verify.sh" > /tmp/claude-1000/s/755317129565/scratchpad/verify-kms.log 2>&1 && echo "✅ verify 7/7" || { grep -E "FAIL|❌" /tmp/claude-1000/s/755317129565/scratchpad/verify-kms.log | head; fail "verify 실패"; }
aws s3api delete-object --bucket "$B" --key _verify/kms-probe.txt >/dev/null 2>&1 || true
echo "✅ 원본 버킷은 SSE-KMS(aws/s3)로 유지: $(enc)"
