#!/usr/bin/env bash
# Worker ASG를 0으로 줄여 EC2를 끈다(과금 절감). AMI·시작 템플릿·ASG 정의는 남긴다. 되돌리기: up-worker.sh는 희망 수를 건드리지 않으므로
# 아래 안내대로 직접 1로 올린다.   infra/down-worker.sh [--dry-run]
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"
# 스케일링 예약·정책을 먼저 지운다: ASG를 0으로 내려도 예약 작업이 남아 있으면 08:25 KST에 Worker가 다시 떠서(NAT·엔드포인트 없이) 부팅 실패를 반복한다. up.sh가 다시 만든다.
for n in specbox-worker-prebatch specbox-worker-postbatch specbox-worker-test; do
  if [[ -n "$(aws autoscaling describe-scheduled-actions --auto-scaling-group-name specbox-worker-asg --scheduled-action-names "$n" --query 'ScheduledUpdateGroupActions[0].ScheduledActionName' --output text 2>/dev/null | sed 's/^None$//')" ]]; then
    if (( DRY )); then say "- 예약 작업 $n 삭제 예정"; else aws autoscaling delete-scheduled-action --auto-scaling-group-name specbox-worker-asg --scheduled-action-name "$n"; say "- 예약 작업 $n 삭제"; fi
  fi
done
if [[ "$(aws autoscaling describe-policies --auto-scaling-group-name specbox-worker-asg --policy-names specbox-worker-backlog --query 'length(ScalingPolicies)' --output text 2>/dev/null)" == "1" ]]; then
  if (( DRY )); then say "- 대상 추적 정책 삭제 예정"; else aws autoscaling delete-policy --auto-scaling-group-name specbox-worker-asg --policy-name specbox-worker-backlog; say "- 대상 추적 정책 삭제"; fi
fi
asg=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names specbox-worker-asg --query 'AutoScalingGroups[0].[MinSize,DesiredCapacity]' --output text 2>/dev/null || true)
if [[ -z "$asg" || "$asg" == None ]]; then say "= Worker ASG 없음"
elif [[ "$asg" == "0	0" ]]; then say "= 이미 0"
elif (( DRY )); then say "- Worker ASG를 0/0으로 줄일 예정"
else aws autoscaling update-auto-scaling-group --auto-scaling-group-name specbox-worker-asg --min-size 0 --desired-capacity 0; say "- Worker ASG 0/0"; fi
(( DRY )) && echo "== DRY-RUN 끝" || echo "✅ 끝. 다시 켜기: aws autoscaling update-auto-scaling-group --auto-scaling-group-name specbox-worker-asg --min-size 1 --desired-capacity 1 (AWS_PROFILE=specbox)"
