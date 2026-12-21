#!/usr/bin/env bash
# P0-I6: Worker — SSM Interface Endpoint(Processing) + Worker AMI(패키지 미리 굽기) + 시작 템플릿 + ASG(최소 1, 최대 3, proc-private-a·b)
#   infra/up-worker.sh --dry-run | (실행) | --verify      --rebake: 패키지가 바뀌었을 때 AMI를 다시 굽는다
# Processing VPC에는 NAT가 없다. Worker는 S3 Gateway·SQS·SSM Interface Endpoint로만 AWS에 닿는다.
# AMI를 굽는 임시 인스턴스는 Service VPC(NAT 사용)에서 잠깐 떴다가 AMI를 만든 뒤 종료된다.
# ⚠ 시간당 과금: Worker EC2, SSM Interface Endpoint(+SQS). 끝내려면 infra/down-worker.sh, infra/down-endpoints.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
REBAKE=0; ARGS=()
for a in "$@"; do [[ "$a" == "--rebake" ]] && REBAKE=1 || ARGS+=("$a"); done
parse_flags "${ARGS[@]+"${ARGS[@]}"}"
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
for v in VPC_PROC SUBNET_PROC_PRIVATE_A SUBNET_PROC_PRIVATE_B SUBNET_SVC_PRIVATE_A SG_WORKER SG_ENDPOINT SG_COLLECTOR RT_SVC_PRIVATE BUCKET_SUFFIX QUEUE_URL ALB_DNS; do
  [[ -n "${!v:-}" ]] || { echo "❌ $v 없음 — 먼저 up-network / up-storage / up-web 를 실행하세요"; exit 1; }
done
B_POST="specbox-postings-$BUCKET_SUFFIX"; B_ORIG="specbox-originals-$BUCKET_SUFFIX"
LT=specbox-worker-lt; ASG=specbox-worker-asg; AMI_TAG=specbox-worker-ami

worker_ami() { aws ec2 describe-images --owners self --filters "Name=tag:Name,Values=$AMI_TAG" "Name=state,Values=available" --query 'sort_by(Images,&CreationDate)[-1].ImageId' --output text 2>/dev/null | sed 's/^None$//' || true; }
ssm_vpce() { q aws ec2 describe-vpc-endpoints --filters "Name=tag:Name,Values=specbox-vpce-ssm-proc" "Name=vpc-endpoint-state,Values=pending,available" --query 'VpcEndpoints[0].VpcEndpointId'; }

worker_activity() {  # 최근 6분 큐 수신/빈 수신 횟수. 롱폴링 Worker는 20초마다 수신을 시도하므로 살아 있으면 0보다 크다(지표는 1~3분 늦게 보임)
  local s e v m act=0; s=$(date -u -d '-6 minutes' +%Y-%m-%dT%H:%M:00); e=$(date -u -d '+1 minutes' +%Y-%m-%dT%H:%M:00)
  for m in NumberOfEmptyReceives NumberOfMessagesReceived; do
    v=$(aws cloudwatch get-metric-statistics --namespace AWS/SQS --metric-name $m --dimensions Name=QueueName,Value=specbox-jobs --start-time "$s" --end-time "$e" --period 360 --statistics Sum --query 'sum(Datapoints[].Sum)' --output text 2>/dev/null || echo 0)
    act=$(python3 -c "print(int(float('${v:-0}'.replace('None','0'))) + $act)")
  done
  echo "$act"
}
verify() {
  local bad=0; ok() { echo "  ✅ $1"; }; ng() { echo "  ❌ $1"; bad=1; }
  echo "== 설계 점검"
  local e st; e=$(ssm_vpce); [[ -n "$e" ]] && st=$(q aws ec2 describe-vpc-endpoints --vpc-endpoint-ids "$e" --query 'VpcEndpoints[0].State')
  [[ "${st:-}" == "available" ]] && ok "SSM Interface Endpoint (Processing) available" || ng "SSM Interface Endpoint 상태: ${st:-없음}"
  [[ -n "$(worker_ami)" ]] && ok "Worker AMI 있음" || ng "Worker AMI 없음"
  local mn desired mx; read -r mn desired mx <<<"$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].[MinSize,DesiredCapacity,MaxSize]' --output text 2>/dev/null || echo '0 0 0')"
  [[ "$mn" == "1" && "$mx" == "3" && "$desired" -ge 1 ]] && ok "Worker ASG 최소 1 / 희망 $desired / 최대 3" || ng "ASG 크기 $mn/$desired/$mx"
  local rows; rows=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=specbox-worker" "Name=instance-state-name,Values=running" --query 'Reservations[].Instances[].[SubnetId,PublicIpAddress||`none`]' --output text)
  [[ -n "$rows" ]] && ok "Worker 인스턴스 running" || ng "running Worker 인스턴스 없음"
  if [[ -n "$rows" ]]; then
    [[ "$rows" != *$'\t'[0-9]* ]] && ok "Worker에 공인 IP 없음" || ng "공인 IP가 있는 Worker: $rows"
    ! grep -q . <<<"$(grep -vE "$SUBNET_PROC_PRIVATE_A|$SUBNET_PROC_PRIVATE_B" <<<"$rows")" && ok "Worker는 Processing 서브넷에만 있음" || ng "Processing 밖에 있는 Worker"
  fi
  # 앱이 실제로 큐를 읽고 있는지(인스턴스가 running이어도 앱이 안 떠 있을 수 있다)
  local act; act=$(worker_activity)
  [[ "$act" -gt 0 ]] && ok "Worker가 큐를 폴링 중 (최근 6분 수신 활동 ${act}회)" || ng "최근 6분 큐 수신 활동 0 — 인스턴스는 떠 있어도 앱이 안 돌고 있을 수 있음(지표 지연이 있으니 3분 뒤 재확인)"
  local nat; nat=$(q aws ec2 describe-route-tables --route-table-ids "$RT_PROC" --query "length(RouteTables[0].Routes[?DestinationCidrBlock=='0.0.0.0/0'])")
  [[ "$nat" == "0" ]] && ok "Processing 라우트에 0.0.0.0/0 없음 (NAT 없음 유지)" || ng "Processing에 기본 경로가 생김"
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}
if (( VERIFY_ONLY )); then verify; exit $?; fi
(( DRY )) && echo "== DRY-RUN: 읽기 전용 조회만 합니다." || echo "== Worker 생성 (리전 $AWS_DEFAULT_REGION)"

echo "[0/5] 선행 확인"
nat=$(q aws ec2 describe-route-tables --route-table-ids "$RT_SVC_PRIVATE" --query "RouteTables[0].Routes[?DestinationCidrBlock=='0.0.0.0/0'].NatGatewayId")
[[ -n "$nat" ]] && say "= Service NAT 경로 있음 (AMI 굽기용)" || { (( DRY )) && say "+ NAT 경로가 없음 → 실행 전 up-nat.sh 필요" || { echo "❌ NAT 경로 없음 → bash infra/up-nat.sh"; exit 1; }; }
aws s3api head-object --bucket "$B_POST" --key deploy/specbox.tar.gz >/dev/null 2>&1 && say "= deploy/specbox.tar.gz 있음" || { (( DRY )) && say "+ 코드 묶음 없음 → 실행 전 deploy.sh --no-refresh" || { echo "❌ 코드 묶음 없음 → bash infra/deploy.sh --no-refresh"; exit 1; }; }

echo "[1/5] SSM Interface Endpoint (Processing) — Worker가 NAT 없이 DB 비밀번호를 SSM에서 읽기 위함 (시간당 과금)"
e=$(ssm_vpce)
if [[ -n "$e" ]]; then say "= 이미 있음 ($e)"
elif (( DRY )); then say "+ 만들 예정 (proc-private-a,b / sg-endpoint / Private DNS)"
else
  e=$(aws ec2 create-vpc-endpoint --vpc-id "$VPC_PROC" --service-name "com.amazonaws.us-east-1.ssm" --vpc-endpoint-type Interface \
      --subnet-ids "$SUBNET_PROC_PRIVATE_A" "$SUBNET_PROC_PRIVATE_B" --security-group-ids "$SG_ENDPOINT" --private-dns-enabled \
      --tag-specifications "$(tag_spec vpc-endpoint specbox-vpce-ssm-proc)" --query VpcEndpoint.VpcEndpointId --output text)
  say "+ 생성 ($e), available 대기 중…"
  for i in $(seq 1 60); do st=$(q aws ec2 describe-vpc-endpoints --vpc-endpoint-ids "$e" --query 'VpcEndpoints[0].State'); [[ "$st" == "available" ]] && break; sleep 5; done
  [[ "$st" == "available" ]] || { echo "❌ SSM Interface Endpoint 상태: $st"; exit 1; }
fi
[[ -n "$e" ]] && save VPCE_SSM_PROC "$e"

echo "[2/5] Worker AMI (패키지만 굽는다. 코드는 부팅 때 S3에서)"
ami=$(worker_ami)
if [[ -n "$ami" ]] && (( ! REBAKE )); then say "= 이미 있음 ($ami)"
elif (( DRY )); then say "+ 임시 인스턴스(Service private, NAT)에서 패키지를 설치하고 AMI 생성 예정 (몇 분)"; ami="(new:ami)"
else
  ud=$(mktemp); trap 'rm -f "$ud"' EXIT
  python3 - "$INFRA_DIR/user-data-worker-build.sh.tmpl" "$B_POST" > "$ud" <<'PY'
import sys
t = open(sys.argv[1], encoding="utf-8").read().replace("__POSTINGS_BUCKET__", sys.argv[2])
assert "__" not in t, "치환되지 않은 자리표시자"
print(t, end="")
PY
  base=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Value --output text)
  bid=$(aws ec2 run-instances --image-id "$base" --instance-type t3.small --block-device-mappings "DeviceName=/dev/xvda,Ebs={VolumeSize=12,VolumeType=gp3,DeleteOnTermination=true}" --subnet-id "$SUBNET_SVC_PRIVATE_A" --security-group-ids "$SG_COLLECTOR" \
        --iam-instance-profile Name=LabInstanceProfile --metadata-options HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=2 \
        --instance-initiated-shutdown-behavior stop --user-data "file://$ud" \
        --tag-specifications "$(tag_spec instance specbox-worker-builder)" --query 'Instances[0].InstanceId' --output text)
  trap 'rm -f "$ud"; aws ec2 terminate-instances --instance-ids "$bid" >/dev/null 2>&1 || true' EXIT      # 실패해도 임시 인스턴스는 남기지 않는다
  say "+ 임시 인스턴스 $bid 시작, 패키지 설치 후 스스로 멈출 때까지 대기(최대 15분)…"
  st=""; for i in $(seq 1 90); do st=$(q aws ec2 describe-instances --instance-ids "$bid" --query 'Reservations[0].Instances[0].State.Name'); [[ "$st" == "stopped" ]] && break; sleep 10; done
  if [[ "$st" != "stopped" ]]; then
    echo "❌ 임시 인스턴스가 멈추지 않음(상태 $st). 콘솔 출력 마지막 부분:"; aws ec2 get-console-output --instance-id "$bid" --latest --output text 2>/dev/null | tail -25; exit 1
  fi
  ami=$(aws ec2 create-image --instance-id "$bid" --name "specbox-worker-$(date +%Y%m%d-%H%M%S)" --description "SpecBox worker packages (code is pulled at boot)" \
        --tag-specifications "$(tag_spec image $AMI_TAG)" "$(tag_spec snapshot $AMI_TAG)" --query ImageId --output text)
  say "+ AMI $ami 생성 중…"; aws ec2 wait image-available --image-ids "$ami"; say "+ AMI available"
  aws ec2 terminate-instances --instance-ids "$bid" >/dev/null; say "  임시 인스턴스 종료"; trap 'rm -f "$ud"' EXIT
fi
save WORKER_AMI "$ami"

echo "[3/5] 시작 템플릿 $LT (t3.small — 임베딩 모델 RSS 약 870MB라 1GB 인스턴스는 부족, sg-worker, LabInstanceProfile, IMDSv2 필수, 공인 IP 없음)"
# 알림: 토픽이 있으면 SNS(up-sns.sh 선행), 없으면 콘솔
if [[ -n "${SNS_TOPIC_ARN:-}" && "$SNS_TOPIC_ARN" != "(new:"* ]]; then NOTIFY_MODE=sns; else NOTIFY_MODE=console; SNS_TOPIC_ARN=""; fi
ud64=$(python3 - "$INFRA_DIR/user-data-worker.sh.tmpl" "$B_POST" "$B_ORIG" "$QUEUE_URL" "http://$ALB_DNS" "$NOTIFY_MODE" "${SNS_TOPIC_ARN:-}" <<'PY'
import base64, sys
t = open(sys.argv[1], encoding="utf-8").read()
for k, v in zip(("__POSTINGS_BUCKET__", "__ORIGINALS_BUCKET__", "__QUEUE_URL__", "__APP_BASE_URL__", "__NOTIFY_MODE__", "__SNS_TOPIC_ARN__"), sys.argv[2:]):
    t = t.replace(k, v)
assert "__" not in t, "치환되지 않은 자리표시자"
print(base64.b64encode(t.encode()).decode())
PY
)
make_data() {
  python3 - "$1" "$ud64" "$SG_WORKER" <<'PY'
import json, sys
ami, ud, sg = sys.argv[1:]
print(json.dumps({"ImageId": ami, "InstanceType": "t3.small", "IamInstanceProfile": {"Name": "LabInstanceProfile"},
  "SecurityGroupIds": [sg], "UserData": ud,
  "MetadataOptions": {"HttpTokens": "required", "HttpEndpoint": "enabled", "HttpPutResponseHopLimit": 2},
  "TagSpecifications": [{"ResourceType": "instance", "Tags": [{"Key": "Name", "Value": "specbox-worker"}, {"Key": "Project", "Value": "specbox"}]}]}))
PY
}
lt_id=$(aws ec2 describe-launch-templates --launch-template-names $LT --query 'LaunchTemplates[0].LaunchTemplateId' --output text 2>/dev/null || true)
if [[ -n "$lt_id" && "$lt_id" != None ]]; then
  cur_ud=$(aws ec2 describe-launch-template-versions --launch-template-id "$lt_id" --versions '$Default' --query 'LaunchTemplateVersions[0].LaunchTemplateData.UserData' --output text)
  cur_ami=$(aws ec2 describe-launch-template-versions --launch-template-id "$lt_id" --versions '$Default' --query 'LaunchTemplateVersions[0].LaunchTemplateData.ImageId' --output text)
  if [[ "$cur_ud" == "$ud64" && "$cur_ami" == "$ami" ]]; then say "= 이미 있음 (변경 없음)"
  elif (( DRY )); then say "+ user-data 또는 AMI가 달라 새 버전을 만들 예정"
  else
    ver=$(aws ec2 create-launch-template-version --launch-template-id "$lt_id" --source-version '$Default' --launch-template-data "$(make_data "$ami")" --query 'LaunchTemplateVersion.VersionNumber' --output text)
    aws ec2 modify-launch-template --launch-template-id "$lt_id" --default-version "$ver" >/dev/null; say "+ 새 버전 $ver 을 기본으로"
  fi
elif (( DRY )); then say "+ 만들 예정"
else
  aws ec2 create-launch-template --launch-template-name $LT --launch-template-data "$(make_data "$ami")" --tag-specifications "$(tag_spec launch-template $LT)" >/dev/null; say "+ 생성"
fi

echo "[4/5] Auto Scaling 그룹 $ASG (최소 1, 최대 3, proc-private-a·b)"
exists=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].AutoScalingGroupName' --output text 2>/dev/null || true)
if [[ -n "$exists" && "$exists" != None ]]; then
  cur_desired=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].DesiredCapacity' --output text)
  say "= 이미 있음 → 최소 1·최대 3으로 맞춤 (희망 수 $cur_desired: 0이면 1로 되살리고, 1 이상이면 건드리지 않음 — 이후 스케일링 몫)"
  if (( ! DRY )); then
    extra=(); [[ "$cur_desired" == "0" ]] && extra=(--desired-capacity 1)
    aws autoscaling update-auto-scaling-group --auto-scaling-group-name $ASG --min-size 1 --max-size 3 "${extra[@]}" --launch-template "LaunchTemplateName=$LT,Version=\$Default"
  fi
elif (( DRY )); then say "+ 만들 예정"
else
  aws autoscaling create-auto-scaling-group --auto-scaling-group-name $ASG --launch-template "LaunchTemplateName=$LT,Version=\$Default" \
    --min-size 1 --desired-capacity 1 --max-size 3 --vpc-zone-identifier "$SUBNET_PROC_PRIVATE_A,$SUBNET_PROC_PRIVATE_B" --health-check-type EC2 \
    --tags "Key=Name,Value=specbox-worker,PropagateAtLaunch=true" "Key=Project,Value=specbox,PropagateAtLaunch=true"; say "+ 생성"
fi

echo "[5/5] Worker 인스턴스 running 대기"
if (( DRY )); then echo "== DRY-RUN 끝"; exit 0; fi
for i in $(seq 1 40); do n=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=specbox-worker" "Name=instance-state-name,Values=running" --query 'length(Reservations[].Instances[])' --output text); [[ "$n" -ge 1 ]] && break; sleep 10; done
say "running $n대. 앱이 큐를 읽기 시작할 때까지 대기(부팅 2~3분 + 지표 지연, 최대 10분)…"
for i in $(seq 1 40); do [[ "$(worker_activity)" -gt 0 ]] && break; sleep 15; done
echo; verify
