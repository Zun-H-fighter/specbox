#!/usr/bin/env bash
# SSM Run Command로 인스턴스 1대에서 셸 명령을 실행하고 출력을 보여 준다(SSH 없음).
#   infra/run-on.sh <Name 태그: specbox-web|specbox-collector> '<명령>'
# Worker(Processing VPC)에는 쓸 수 없다: ec2messages/ssmmessages 엔드포인트가 없어 명령이 전달되지 않는다(설계상 일부러 안 달았음).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
name=${1:?사용법: run-on.sh <specbox-web|specbox-collector> '<명령>'}; cmd=${2:?명령이 필요합니다}
[[ "$name" == "specbox-worker" ]] && { echo "❌ Worker에는 Run Command가 전달되지 않습니다(Processing에는 해당 엔드포인트 없음)"; exit 1; }
[[ "$name" == "specbox-web" || "$name" == "specbox-collector" ]] || { echo "❌ 허용 대상: specbox-web, specbox-collector"; exit 1; }
inst=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$name" "Name=instance-state-name,Values=running" --query 'Reservations[].Instances[0].InstanceId | [0]' --output text)
[[ -n "$inst" && "$inst" != None ]] || { echo "❌ running $name 인스턴스 없음"; exit 1; }
params=$(python3 -c 'import json,sys; print(json.dumps({"commands":[sys.argv[1]],"executionTimeout":["300"]}))' "$cmd")
id=$(aws ssm send-command --document-name AWS-RunShellScript --instance-ids "$inst" --parameters "$params" --query Command.CommandId --output text)
for i in $(seq 1 100); do
  st=$(aws ssm get-command-invocation --command-id "$id" --instance-id "$inst" --query Status --output text 2>/dev/null || echo Pending)
  [[ "$st" =~ ^(Success|Failed|Cancelled|TimedOut)$ ]] && break; sleep 3
done
aws ssm get-command-invocation --command-id "$id" --instance-id "$inst" --query 'StandardOutputContent' --output text
err=$(aws ssm get-command-invocation --command-id "$id" --instance-id "$inst" --query 'StandardErrorContent' --output text); [[ -n "$err" && "$err" != None ]] && echo "$err" >&2
[[ "$st" == "Success" ]] || { echo "[run-on] 상태: $st" >&2; [[ "$st" == "Pending" ]] && aws ssm cancel-command --command-id "$id" >/dev/null 2>&1; exit 1; }
