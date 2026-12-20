#!/usr/bin/env bash
# Worker 동작 확인(P0-I6 완료 기준 + P1-B6 DLQ 시연 재료):
#  A) 성공 경로: recommend_batch를 보내면 Worker가 SQS Interface Endpoint로 받아 DB(Peering)에 접속해 처리하고 큐에서 지운다.
#  B) 실패 경로: fail_test를 보내면 3번 받은 뒤 SQS가 DLQ로 옮긴다. 확인 뒤 DLQ에 남은 이 시험 메시지만 지운다.
#     --keep: 지우지 않고 남겨 둔다(콘솔 캡처용). 캡처 뒤 DLQ에서 직접 "메시지 삭제"를 하거나 다시 실행(--keep 없이)하면 정리된다.
# 시작 때 두 큐가 비어 있지 않으면 중단한다(남의 메시지와 섞이지 않게).   infra/test-worker-dlq.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
KEEP=0; [[ "${1:-}" == "--keep" ]] && KEEP=1
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
: "${QUEUE_URL:?}" "${QUEUE_DLQ_URL:?}"
ts() { date +%H:%M:%S; }
count() {  # 큐URL → 보이는+처리중+지연 메시지 수
  aws sqs get-queue-attributes --queue-url "$1" --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible ApproximateNumberOfMessagesDelayed \
    --query 'sum(map(&to_number(@), values(Attributes)))' --output text
}
body() { printf '{"job_type":"%s","payload":{},"requested_at":"%s","attempt":1}' "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"; }

[[ "$(count "$QUEUE_URL")" == "0" && "$(count "$QUEUE_DLQ_URL")" == "0" ]] || { echo "❌ 큐가 비어 있지 않음 (jobs=$(count "$QUEUE_URL"), dlq=$(count "$QUEUE_DLQ_URL")) — 확인 후 다시 실행"; exit 1; }
echo "$(ts) 시작: 두 큐 모두 비어 있음"

echo "== A) 성공 경로: recommend_batch"
aws sqs send-message --queue-url "$QUEUE_URL" --message-body "$(body recommend_batch)" >/dev/null
echo "$(ts) recommend_batch 전송"
# SQS의 근사 메시지 수는 전송 직후 몇 초간 0으로 보일 수 있다(집계 지연). 0을 한 번 본 것으로 "처리됨"이라 하지 않고 30초 연속 0이어야 통과.
okA=""; zeros=0; for i in $(seq 1 36); do sleep 5; n=$(count "$QUEUE_URL"); echo "$(ts) jobs 큐 남은 메시지=$n"; if [[ "$n" == "0" ]]; then zeros=$((zeros+1)); else zeros=0; fi; [[ "$zeros" -ge 6 ]] && { okA=1; break; }; done
[[ -n "$okA" ]] && echo "✅ A) Worker가 처리하고 큐에서 삭제함" || { echo "❌ A) 2분 안에 처리되지 않음 — Worker가 큐를 못 읽거나 DB 접속 실패(콘솔 출력/ASG 확인)"; exit 1; }

echo "== B) 실패 경로: fail_test → 3회 수신 → DLQ"
aws sqs send-message --queue-url "$QUEUE_URL" --message-body "$(body fail_test)" >/dev/null
echo "$(ts) fail_test 전송"
okB=""; for i in $(seq 1 60); do sleep 10; d=$(count "$QUEUE_DLQ_URL"); j=$(count "$QUEUE_URL"); (( i % 3 == 1 )) && echo "$(ts) jobs=$j dlq=$d"; [[ "$d" -ge 1 ]] && { okB=1; break; }; done
[[ -n "$okB" ]] || { echo "❌ B) 10분 안에 DLQ로 가지 않음"; exit 1; }
echo "$(ts) DLQ에 도착"
if (( KEEP )); then echo "✅ B) fail_test가 DLQ에 도착함. --keep이라 지우지 않았습니다 → 지금 콘솔 SQS > specbox-jobs-dlq 에서 캡처하세요"; exit 0; fi
rm_json=$(aws sqs receive-message --queue-url "$QUEUE_DLQ_URL" --max-number-of-messages 1 --wait-time-seconds 10 --query 'Messages[0].[ReceiptHandle,Body]' --output text)
handle=${rm_json%%$'\t'*}; mbody=${rm_json#*$'\t'}
if [[ "$mbody" == *'"job_type":"fail_test"'* ]]; then
  aws sqs delete-message --queue-url "$QUEUE_DLQ_URL" --receipt-handle "$handle"; echo "✅ B) fail_test가 DLQ로 이동함 (시험 메시지는 DLQ에서 지움)"
else echo "❌ B) DLQ 메시지가 fail_test가 아님 — 지우지 않고 중단"; exit 1; fi
echo "✅ 모두 통과"
