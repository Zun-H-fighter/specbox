#!/usr/bin/env bash
# P1-I11: SNS 토픽 specbox-alerts + Processing의 SNS Interface Endpoint(Worker가 NAT 없이 발행). 이메일 구독은 사람이 infra/subscribe-email.sh 로.
#   infra/up-sns.sh --dry-run | (실행) | --verify
# ⚠ SNS Interface Endpoint는 시간당 과금 → down-endpoints.sh가 지운다(토픽은 무료라 남긴다).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
for v in VPC_PROC SUBNET_PROC_PRIVATE_A SUBNET_PROC_PRIVATE_B SG_ENDPOINT; do [[ -n "${!v:-}" ]] || { echo "❌ $v 없음 — 먼저 up-network.sh"; exit 1; }; done
TOPIC=specbox-alerts
topic_arn() { aws sns list-topics --query "Topics[?ends_with(TopicArn, ':$TOPIC')].TopicArn | [0]" --output text 2>/dev/null | sed 's/^None$//'; }
sns_vpce() { q aws ec2 describe-vpc-endpoints --filters "Name=tag:Name,Values=specbox-vpce-sns-proc" "Name=vpc-endpoint-state,Values=pending,available" --query 'VpcEndpoints[0].VpcEndpointId'; }

verify() {
  local bad=0; ok() { echo "  ✅ $1"; }; ng() { echo "  ❌ $1"; bad=1; }
  echo "== 점검"
  local t e st n; t=$(topic_arn); [[ -n "$t" ]] && ok "SNS 토픽 $TOPIC 있음" || ng "토픽 없음"
  e=$(sns_vpce); [[ -n "$e" ]] && st=$(q aws ec2 describe-vpc-endpoints --vpc-endpoint-ids "$e" --query 'VpcEndpoints[0].State')
  [[ "${st:-}" == "available" ]] && ok "SNS Interface Endpoint (Processing) available" || ng "SNS Interface Endpoint 상태: ${st:-없음}"
  if [[ -n "$t" ]]; then
    n=$(aws sns list-subscriptions-by-topic --topic-arn "$t" --query "length(Subscriptions[?SubscriptionArn!='PendingConfirmation'])" --output text)
    [[ "$n" -ge 1 ]] && ok "확인 완료된 구독 ${n}개" || echo "  ⚠ 확인 완료된 구독이 없음 — 사람이 bash infra/subscribe-email.sh 실행 후 받은 메일의 'Confirm subscription'을 클릭해야 메일이 간다"
  fi
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}
if (( VERIFY_ONLY )); then verify; exit $?; fi
(( DRY )) && echo "== DRY-RUN: 읽기 전용 조회만 합니다." || echo "== SNS 생성"

echo "[1/2] 토픽 $TOPIC"
t=$(topic_arn)
if [[ -n "$t" ]]; then say "= 이미 있음"
elif (( DRY )); then say "+ 만들 예정"; t="(new:topic)"
else t=$(aws sns create-topic --name $TOPIC --tags Key=Project,Value=specbox --query TopicArn --output text); say "+ 생성"; fi
save SNS_TOPIC_ARN "$t"

echo "[2/2] SNS Interface Endpoint (Processing, 시간당 과금)"
e=$(sns_vpce)
if [[ -n "$e" ]]; then say "= 이미 있음 ($e)"
elif (( DRY )); then say "+ 만들 예정 (proc-private-a,b / sg-endpoint / Private DNS)"
else
  e=$(aws ec2 create-vpc-endpoint --vpc-id "$VPC_PROC" --service-name "com.amazonaws.us-east-1.sns" --vpc-endpoint-type Interface \
      --subnet-ids "$SUBNET_PROC_PRIVATE_A" "$SUBNET_PROC_PRIVATE_B" --security-group-ids "$SG_ENDPOINT" --private-dns-enabled \
      --tag-specifications "$(tag_spec vpc-endpoint specbox-vpce-sns-proc)" --query VpcEndpoint.VpcEndpointId --output text)
  say "+ 생성 ($e), available 대기 중…"
  for i in $(seq 1 60); do st=$(q aws ec2 describe-vpc-endpoints --vpc-endpoint-ids "$e" --query 'VpcEndpoints[0].State'); [[ "$st" == "available" ]] && break; sleep 5; done
  [[ "$st" == "available" ]] || { echo "❌ SNS Interface Endpoint 상태: $st"; exit 1; }
fi
[[ -n "$e" ]] && save VPCE_SNS_PROC "$e"
if (( DRY )); then echo "== DRY-RUN 끝"; else echo; verify; fi
