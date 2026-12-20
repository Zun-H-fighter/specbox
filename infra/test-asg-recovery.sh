#!/usr/bin/env bash
# P0-I5 완료 기준 확인: Web 인스턴스 1대를 종료해도 ALB 응답이 유지되고, ASG가 새 인스턴스로 복구하는지.
# (자기 ASG의 인스턴스 1대만 종료한다. 읽기 전용 점검 + 인스턴스 1대 종료)  infra/test-asg-recovery.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
ASG=specbox-web-asg; TG_ARN=${TG_ARN:?}; DNS=${ALB_DNS:?}
healthy() { aws elbv2 describe-target-health --target-group-arn "$TG_ARN" --query 'length(TargetHealthDescriptions[?TargetHealth.State==`healthy`])' --output text; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://$DNS/health" || echo 000; }
ts() { date +%H:%M:%S; }

[[ "$(healthy)" == "2" ]] || { echo "❌ 시작 시 healthy가 2가 아님: $(healthy)"; exit 1; }
victim=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].Instances[0].InstanceId' --output text)
echo "$(ts) 시작: healthy=$(healthy), 종료 대상 $victim"
aws ec2 terminate-instances --instance-ids "$victim" >/dev/null
echo "$(ts) 종료 요청"
fail=0; total=0; recovered=""; seen_low=""
for i in $(seq 1 120); do                                   # 5초 간격 최대 10분
  c=$(code); total=$((total+1)); [[ "$c" == "200" ]] || fail=$((fail+1))
  n=$(healthy); inst=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'length(AutoScalingGroups[0].Instances)' --output text)
  (( i % 6 == 1 )) && echo "$(ts) /health=$c healthy=$n asg_instances=$inst"
  if [[ "$n" == "2" && -n "$seen_low" ]]; then recovered=1; break; fi
  [[ "$n" -lt 2 ]] && seen_low=1
  sleep 5
done
echo "$(ts) 응답 ${total}회 중 200이 아닌 것 ${fail}회, 복구=${recovered:-아니오}"
[[ -n "$recovered" ]] && echo "✅ 인스턴스 1대 종료 후에도 응답 유지·ASG가 복구함" || { echo "❌ 10분 안에 복구 확인 못 함"; exit 1; }
