#!/usr/bin/env bash
# P1-I10: Worker ASG 스케일링 — 예약 작업(08:25 KST 희망 2 → 09:30 KST 희망 1) + 대상 추적(인스턴스당 큐 백로그).
#   infra/up-scaling.sh --dry-run | (실행) | --verify | --test-scale-out
#   --test-scale-out: 지금부터 1분 뒤에 희망 2가 되는 임시 예약 작업을 만들어 실제로 인스턴스가 늘고 앱이 큐를 읽는지 본 뒤, 임시 작업을 지우고 희망 1로 돌린다.
# 배치(수집 08:30 → 추천 재계산)가 몰리는 시각 직전에 미리 늘리고(예약), 큐 적체로 보정(대상 추적)한다. 부하는 사용자 트래픽이 아니라 아침 배치다(SPEC 5-3).
# down.sh가 ASG를 0으로 내릴 때 이 예약·정책이 남아 있으면 08:25에 NAT·엔드포인트 없이 Worker가 떠서 부팅 실패 루프가 되므로, down-worker.sh가 지우고 up.sh가 다시 만든다.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
TEST=0; ARGS=()
for a in "$@"; do [[ "$a" == "--test-scale-out" ]] && TEST=1 || ARGS+=("$a"); done
parse_flags "${ARGS[@]+"${ARGS[@]}"}"
ASG=specbox-worker-asg; POLICY=specbox-worker-backlog; TARGET=10

asg_exists() { [[ "$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'length(AutoScalingGroups)' --output text)" == "1" ]]; }
sched() { aws autoscaling describe-scheduled-actions --auto-scaling-group-name $ASG --query "ScheduledUpdateGroupActions[?ScheduledActionName=='$1'].[Recurrence,DesiredCapacity,TimeZone]" --output text; }

verify() {
  local bad=0; ok() { echo "  ✅ $1"; }; ng() { echo "  ❌ $1"; bad=1; }
  echo "== 점검"
  local a; a=$(sched specbox-worker-prebatch); [[ "$a" == *"25 8 * * *"*2*Asia/Seoul* ]] && ok "예약: 매일 08:25 KST 희망 2" || ng "prebatch 예약 이상: $a"
  a=$(sched specbox-worker-postbatch); [[ "$a" == *"30 9 * * *"*1*Asia/Seoul* ]] && ok "예약: 매일 09:30 KST 희망 1" || ng "postbatch 예약 이상: $a"
  a=$(aws autoscaling describe-policies --auto-scaling-group-name $ASG --policy-names $POLICY --query 'ScalingPolicies[0].[PolicyType,TargetTrackingConfiguration.TargetValue]' --output text 2>/dev/null)
  [[ "$a" == "TargetTrackingScaling"*"$TARGET"* ]] && ok "대상 추적 정책: 인스턴스당 백로그 목표 $TARGET" || ng "대상 추적 정책 이상: $a"
  a=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].EnabledMetrics[?Metric==`GroupInServiceInstances`].Granularity' --output text)
  [[ "$a" == "1Minute" ]] && ok "그룹 지표 GroupInServiceInstances 수집(1분)" || ng "그룹 지표 수집 꺼짐"
  a=$(aws cloudwatch describe-alarms --alarm-name-prefix "TargetTracking-$ASG" --query 'length(MetricAlarms)' --output text)
  [[ "$a" -ge 2 ]] && ok "대상 추적이 만든 CloudWatch 알람 ${a}개(확장·축소)" || ng "대상 추적 알람 없음"
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}
if (( VERIFY_ONLY )); then verify; exit $?; fi

if ! asg_exists; then (( DRY )) && { say "+ (Worker ASG가 아직 없음 — 실제 실행 때는 먼저 up-worker.sh)"; exit 0; } || { echo "❌ Worker ASG 없음 → 먼저 bash infra/up-worker.sh"; exit 1; }; fi
(( DRY )) && echo "== DRY-RUN: 읽기 전용 조회만 합니다." || echo "== 스케일링 설정"

echo "[1/4] 그룹 지표 수집(GroupInServiceInstances, 1분) — 인스턴스당 백로그 계산용"
if (( DRY )); then say "+ 켤 예정"; else aws autoscaling enable-metrics-collection --auto-scaling-group-name $ASG --granularity 1Minute --metrics GroupInServiceInstances GroupDesiredCapacity GroupTotalInstances; say "= 켬(이미 켜져 있어도 같은 결과)"; fi

echo "[2/4] 예약 작업(Asia/Seoul): 08:25 희망 2 / 09:30 희망 1"
put_sched() { if (( DRY )); then say "+ $1 ($2, 희망 $3)"; else aws autoscaling put-scheduled-update-group-action --auto-scaling-group-name $ASG --scheduled-action-name "$1" --recurrence "$2" --time-zone Asia/Seoul --desired-capacity "$3"; say "= $1 ($2 KST, 희망 $3)"; fi; }
put_sched specbox-worker-prebatch "25 8 * * *" 2
put_sched specbox-worker-postbatch "30 9 * * *" 1

echo "[3/4] 대상 추적 정책 $POLICY (인스턴스당 큐 백로그 목표 $TARGET)"
cfg=$(python3 - "$ASG" "$TARGET" <<'PY'
import json, sys
asg, target = sys.argv[1], float(sys.argv[2])
q = {"Namespace": "AWS/SQS", "MetricName": "ApproximateNumberOfMessagesVisible", "Dimensions": [{"Name": "QueueName", "Value": "specbox-jobs"}]}
g = {"Namespace": "AWS/AutoScaling", "MetricName": "GroupInServiceInstances", "Dimensions": [{"Name": "AutoScalingGroupName", "Value": asg}]}
print(json.dumps({"TargetValue": target, "CustomizedMetricSpecification": {"Metrics": [
  {"Label": "Visible messages", "Id": "m1", "MetricStat": {"Metric": q, "Stat": "Average"}, "ReturnData": False},
  {"Label": "In-service instances", "Id": "m2", "MetricStat": {"Metric": g, "Stat": "Average"}, "ReturnData": False},
  {"Label": "Backlog per instance", "Id": "e1", "Expression": "m1/m2", "ReturnData": True}]}}))
PY
)
if (( DRY )); then say "+ 만들 예정"; else
  aws autoscaling put-scaling-policy --auto-scaling-group-name $ASG --policy-name $POLICY --policy-type TargetTrackingScaling --target-tracking-configuration "$cfg" >/dev/null; say "= 적용"; fi

echo "[4/4] 점검"
if (( DRY )); then echo "== DRY-RUN 끝"; exit 0; fi
verify || exit 1

if (( TEST )); then
  echo; echo "== 스케일 아웃 시험: 1분 뒤 희망 2 (임시 예약 작업)"
  [[ "$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].DesiredCapacity' --output text)" == "1" ]] || { echo "❌ 시작 희망 수가 1이 아님 — 중단"; exit 1; }
  # 정리: 일회성 예약 작업은 실행되면 AWS가 스스로 지우므로 삭제는 실패해도 된다(set -e 아래에서 핸들러가 중간에 멈추지 않게 각 명령에 || true).
  trap 'aws autoscaling delete-scheduled-action --auto-scaling-group-name $ASG --scheduled-action-name specbox-worker-test >/dev/null 2>&1 || true; aws autoscaling update-auto-scaling-group --auto-scaling-group-name $ASG --desired-capacity 1 >/dev/null 2>&1 || true; echo "[정리] 임시 예약 작업 삭제(이미 실행되어 자동 삭제됐을 수 있음), 희망 1로 복귀"' EXIT
  at=$(date -u -d '+75 seconds' +%Y-%m-%dT%H:%M:%SZ)
  aws autoscaling put-scheduled-update-group-action --auto-scaling-group-name $ASG --scheduled-action-name specbox-worker-test --start-time "$at" --desired-capacity 2
  echo "$(date +%H:%M:%S) 임시 예약 작업 등록(시작 $at)"
  n=1; for i in $(seq 1 60); do sleep 10; n=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'length(AutoScalingGroups[0].Instances[?LifecycleState==`InService`])' --output text); d=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].DesiredCapacity' --output text); (( i % 3 == 0 )) && echo "$(date +%H:%M:%S) 희망=$d InService=$n"; [[ "$n" -ge 2 ]] && break; done
  [[ "$n" -ge 2 ]] && echo "✅ 예약 작업으로 Worker가 2대로 늘었다(InService $n)" || { echo "❌ 10분 안에 2대가 되지 않음"; exit 1; }
  aws autoscaling describe-scaling-activities --auto-scaling-group-name $ASG --max-items 3 --query 'Activities[].[StartTime,StatusCode,Cause]' --output text | cut -c1-200
fi
