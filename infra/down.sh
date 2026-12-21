#!/usr/bin/env bash
# P0-I9: 하루 끝 비용 정리 — 시간당 과금되는 것을 내린다. 데이터(RDS·S3·SQS 정의·AMI·시작 템플릿·VPC)는 남긴다.
#   infra/down.sh [--dry-run]      복원: infra/up.sh
# 순서: Web·Worker·수집기 ASG 0 → ALB 삭제 → Interface Endpoint(SQS·SSM·SNS) 삭제 → NAT·EIP 삭제 → RDS 중지
# ⚠ 이걸 돌리면 콘솔 캡처용 화면(대상 그룹 healthy, ALB 접속 등)도 사라진다. 캡처를 마친 뒤 실행할 것.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"; flag=(); (( DRY )) && flag=(--dry-run)
echo "== 정리 시작 $(date '+%H:%M:%S') $( (( DRY )) && echo '(DRY-RUN)')"

echo "[1/5] Web ASG 0, ALB 삭제"; bash "$INFRA_DIR/down-web.sh" "${flag[@]}"
echo "[2/5] Worker ASG 0";        bash "$INFRA_DIR/down-worker.sh" "${flag[@]}"
echo "[3/5] 수집기 ASG 0"
c=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names specbox-collector-asg --query 'AutoScalingGroups[0].[MinSize,DesiredCapacity]' --output text 2>/dev/null || true)
if [[ -z "$c" || "$c" == None ]]; then say "= 수집기 ASG 없음"
elif [[ "$c" == "0	0" ]]; then say "= 이미 0"
elif (( DRY )); then say "- 수집기 ASG를 0/0으로 줄일 예정"
else aws autoscaling update-auto-scaling-group --auto-scaling-group-name specbox-collector-asg --min-size 0 --desired-capacity 0; say "- 수집기 ASG 0/0"; fi
echo "[4/5] Interface Endpoint(SQS·SSM·SNS) 삭제"; bash "$INFRA_DIR/down-endpoints.sh" "${flag[@]}"
echo "[5/5] 인스턴스 종료를 기다린 뒤 NAT 삭제, RDS 중지"
if (( ! DRY )); then
  for i in $(seq 1 40); do
    n=$(aws ec2 describe-instances --filters "Name=tag:Project,Values=specbox" "Name=instance-state-name,Values=pending,running,shutting-down,stopping" --query 'length(Reservations[].Instances[])' --output text)
    [[ "$n" == "0" ]] && break; sleep 15
  done
  say "남은 인스턴스 ${n}대"
fi
bash "$INFRA_DIR/down-nat.sh" "${flag[@]}"
bash "$INFRA_DIR/down-rds.sh" "${flag[@]}"
echo "== 정리 끝 $(date '+%H:%M:%S'). 남는 비용: S3·EBS 스냅샷(AMI)·중지된 RDS 저장 공간. 복원: bash infra/up.sh"
echo "   (RDS는 중지 7일 뒤 자동으로 다시 시작되니 오래 쉴 때는 다시 확인)"
