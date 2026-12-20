#!/usr/bin/env bash
# Web 비용 절감: ASG를 0으로 줄이고(EC2 종료) ALB를 지운다. 대상 그룹·시작 템플릿·ASG 정의는 남겨 둔다.
# 다시 올리기: bash infra/up-web.sh (ASG를 2/2/4로 되돌리고 ALB를 다시 만든다. ALB 주소는 바뀔 수 있다)
#   infra/down-web.sh [--dry-run]
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"
asg=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names specbox-web-asg --query 'AutoScalingGroups[0].[MinSize,DesiredCapacity]' --output text 2>/dev/null || true)
if [[ -z "$asg" || "$asg" == None ]]; then say "= ASG 없음"
elif [[ "$asg" == "0	0" ]]; then say "= ASG 이미 0"
elif (( DRY )); then say "- ASG를 0/0으로 줄일 예정"
else aws autoscaling update-auto-scaling-group --auto-scaling-group-name specbox-web-asg --min-size 0 --desired-capacity 0; say "- ASG 0/0 (EC2 종료 진행)"; fi
a=$(aws elbv2 describe-load-balancers --names specbox-alb --query 'LoadBalancers[0].LoadBalancerArn' --output text 2>/dev/null || true)
if [[ -z "$a" || "$a" == None ]]; then say "= ALB 없음"
elif (( DRY )); then say "- ALB 삭제 예정"
else aws elbv2 delete-load-balancer --load-balancer-arn "$a"; say "- ALB 삭제 요청"; fi
(( DRY )) && echo "== DRY-RUN 끝" || echo "✅ 끝 (NAT도 안 쓰면 bash infra/down-nat.sh)"
