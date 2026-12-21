#!/usr/bin/env bash
# P1-I12: CloudWatch 알람 specbox-dlq-not-empty — DLQ(specbox-jobs-dlq)에 메시지가 1건 이상이면 SNS 토픽 specbox-alerts로 알린다.
#   infra/up-alarm.sh --dry-run | (실행) | --verify | --test(DLQ에 fail_test를 남겨 ALARM 전이를 확인하고 정리)
# 근거: 실패한 작업은 DLQ에 조용히 쌓이므로, 쌓이는 즉시 사람이 알아야 한다. 알람 자체는 무료 범위(표준 알람 10개)다.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
TEST=0; ARGS=(); for a in "$@"; do [[ "$a" == "--test" ]] && TEST=1 || ARGS+=("$a"); done
parse_flags "${ARGS[@]+"${ARGS[@]}"}"
ALARM=specbox-dlq-not-empty
topic=$(aws sns list-topics --query "Topics[?ends_with(TopicArn, ':specbox-alerts')].TopicArn | [0]" --output text | sed 's/^None$//')
[[ -n "$topic" ]] || { echo "❌ SNS 토픽 없음 → 먼저 bash infra/up-sns.sh"; exit 1; }
state() { aws cloudwatch describe-alarms --alarm-names $ALARM --query 'MetricAlarms[0].StateValue' --output text | sed 's/^None$//'; }
verify() {
  local bad=0 a; echo "== 점검"
  a=$(aws cloudwatch describe-alarms --alarm-names $ALARM --query 'MetricAlarms[0].[MetricName,Threshold,ComparisonOperator,AlarmActions[0]]' --output text)
  [[ "$a" == "ApproximateNumberOfMessagesVisible"*"1.0"*GreaterThanOrEqualToThreshold*"$topic" ]] && echo "  ✅ DLQ 보이는 메시지 ≥ 1 → SNS 토픽 (현재 상태 $(state))" || { echo "  ❌ 알람 설정 이상: $a"; bad=1; }
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}
(( VERIFY_ONLY )) && { verify; exit $?; }
echo "[1/1] 알람 $ALARM"
if (( DRY )); then say "+ (만들거나 같은 내용으로 맞출 예정) 1분 주기, 1회 평가, 결측은 정상 취급"; echo "== DRY-RUN 끝"; exit 0; fi
aws cloudwatch put-metric-alarm --alarm-name $ALARM --alarm-description "specbox-jobs-dlq에 실패한 작업이 쌓였습니다" \
  --namespace AWS/SQS --metric-name ApproximateNumberOfMessagesVisible --dimensions Name=QueueName,Value=specbox-jobs-dlq \
  --statistic Maximum --period 60 --evaluation-periods 1 --threshold 1 --comparison-operator GreaterThanOrEqualToThreshold \
  --treat-missing-data notBreaching --alarm-actions "$topic"
say "= 적용"; verify || exit 1
if (( TEST )); then
  echo; echo "== 시험: DLQ에 fail_test를 남기고 ALARM 전이를 기다린다(최대 8분)"
  bash "$INFRA_DIR/test-worker-dlq.sh" --keep || exit 1
  for i in $(seq 1 48); do [[ "$(state)" == "ALARM" ]] && break; sleep 10; done
  [[ "$(state)" == "ALARM" ]] && echo "✅ $(date +%T) 알람이 ALARM으로 전이(SNS로 통지됨)" || echo "❌ ALARM이 되지 않음(상태 $(state))"
  aws cloudwatch describe-alarm-history --alarm-name $ALARM --history-item-type StateUpdate --max-items 2 --query 'AlarmHistoryItems[].[Timestamp,HistorySummary]' --output text
  echo "== 정리: DLQ의 시험 메시지 삭제(상태는 몇 분 뒤 OK로 돌아간다)"
  # 시험은 시작할 때 두 큐가 비어 있어야 하므로(test-worker-dlq.sh), DLQ에는 이 시험의 fail_test뿐이다 → DLQ를 직접 비운다(purge는 60초에 한 번만 가능).
  d=$(aws sqs get-queue-url --queue-name specbox-jobs-dlq --query QueueUrl --output text)
  aws sqs purge-queue --queue-url "$d" && echo "✅ DLQ 비움"
fi
