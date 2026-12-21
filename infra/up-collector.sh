#!/usr/bin/env bash
# P0-I7: 수집기 — Service private의 EC2 1대(ASG 1/1/1로 죽으면 복구), sg-collector(인바운드 없음, RDS 허용 목록에 없음), 매일 08:30 KST systemd 타이머.
#   infra/up-collector.sh --dry-run | (실행) | --verify
# 선행: up-network/up-storage/up-nat, deploy.sh. API 키는 사람이 `bash infra/put-api-key.sh`로 SSM에 넣는다(없어도 인스턴스는 뜬다).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
for v in SUBNET_SVC_PRIVATE_A SUBNET_SVC_PRIVATE_B SG_COLLECTOR RT_SVC_PRIVATE BUCKET_SUFFIX QUEUE_URL; do
  [[ -n "${!v:-}" ]] || { echo "❌ $v 없음 — 먼저 up-network / up-storage 를 실행하세요"; exit 1; }
done
B_POST="specbox-postings-$BUCKET_SUFFIX"; LT=specbox-collector-lt; ASG=specbox-collector-asg

verify() {
  local bad=0; ok() { echo "  ✅ $1"; }; ng() { echo "  ❌ $1"; bad=1; }
  echo "== 설계 점검"
  local rows; rows=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=specbox-collector" "Name=instance-state-name,Values=running" --query 'Reservations[].Instances[].[InstanceId,PublicIpAddress||`none`,SecurityGroups[0].GroupId,length(SecurityGroups)]' --output text)
  [[ -n "$rows" ]] && ok "수집기 인스턴스 running" || ng "running 수집기 없음"
  if [[ -n "$rows" ]]; then
    [[ "$rows" == *$'\tnone\t'* ]] && ok "공인 IP 없음" || ng "공인 IP 있음"
    [[ "$rows" == *"$SG_COLLECTOR"$'\t'1 ]] && ok "보안 그룹은 sg-collector 하나뿐" || ng "보안 그룹 점검 실패: $rows"
  fi
  local allowed; allowed=$(q aws ec2 describe-security-groups --group-ids "$SG_RDS" --query 'SecurityGroups[0].IpPermissions[].UserIdGroupPairs[].GroupId')
  [[ "$allowed" != *"$SG_COLLECTOR"* ]] && ok "sg-rds 허용 목록에 sg-collector 없음" || ng "sg-rds가 sg-collector를 허용함"
  if [[ -n "$rows" ]]; then
    local out; out=$(bash "$INFRA_DIR/run-on.sh" specbox-collector "systemctl is-enabled specbox-collector.timer; systemctl is-active specbox-collector.timer; systemctl list-timers specbox-collector.timer --no-pager | head -3; grep -c '^DB_' /etc/specbox/collector.env || true" 2>&1 || true)
    [[ "$out" == *enabled*active* ]] && ok "타이머 enabled·active" || ng "타이머 상태 점검 실패: ${out:0:120}"
    [[ "$out" == *$'\n0' || "$out" == 0 ]] && ok "환경 파일에 DB_* 없음" || ng "환경 파일에 DB_*가 있거나 확인 실패"
    echo "$out" | sed -n 3,4p | sed 's/^/     /'
    local n2; n2=$(bash "$INFRA_DIR/run-on.sh" specbox-collector "systemctl is-enabled specbox-notify.timer; systemctl is-active specbox-notify.timer; systemctl list-timers specbox-notify.timer --no-pager | sed -n 2p" 2>&1 || true)
    [[ "$n2" == *enabled*active* ]] && ok "알림 발송 타이머(09:00 KST) enabled·active" || ng "알림 타이머 점검 실패: ${n2:0:100}"
  fi
  aws ssm get-parameter --name /specbox/data_go_kr_key --query Parameter.Type --output text >/dev/null 2>&1 && ok "SSM /specbox/data_go_kr_key 있음" || echo "  ⚠ SSM /specbox/data_go_kr_key 없음 — 수집은 키를 넣어야 동작: bash infra/put-api-key.sh"
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}
if (( VERIFY_ONLY )); then verify; exit $?; fi
(( DRY )) && echo "== DRY-RUN: 읽기 전용 조회만 합니다." || echo "== 수집기 생성"
[[ -n "$(q aws ec2 describe-route-tables --route-table-ids "$RT_SVC_PRIVATE" --query "RouteTables[0].Routes[?DestinationCidrBlock=='0.0.0.0/0'].NatGatewayId")" ]] || { (( DRY )) || { echo "❌ NAT 경로 없음 → bash infra/up-nat.sh"; exit 1; }; say "+ NAT 경로 없음(실행 전 up-nat.sh 필요)"; }
aws s3api head-object --bucket "$B_POST" --key deploy/specbox.tar.gz >/dev/null 2>&1 || { (( DRY )) || { echo "❌ 코드 묶음 없음 → bash infra/deploy.sh --no-refresh"; exit 1; }; }

ud64=$(python3 - "$INFRA_DIR/user-data-collector.sh.tmpl" "$B_POST" "$QUEUE_URL" <<'PY'
import base64, sys
t = open(sys.argv[1], encoding="utf-8").read()
for k, v in zip(("__POSTINGS_BUCKET__", "__QUEUE_URL__"), sys.argv[2:]):
    t = t.replace(k, v)
assert "__" not in t, "치환되지 않은 자리표시자"
print(base64.b64encode(t.encode()).decode())
PY
)
make_data() {
  python3 - "$1" "$ud64" "$SG_COLLECTOR" <<'PY'
import json, sys
ami, ud, sg = sys.argv[1:]
print(json.dumps({"ImageId": ami, "InstanceType": "t3.micro", "IamInstanceProfile": {"Name": "LabInstanceProfile"},
  "SecurityGroupIds": [sg], "UserData": ud,
  "MetadataOptions": {"HttpTokens": "required", "HttpEndpoint": "enabled", "HttpPutResponseHopLimit": 2},
  "TagSpecifications": [{"ResourceType": "instance", "Tags": [{"Key": "Name", "Value": "specbox-collector"}, {"Key": "Project", "Value": "specbox"}]}]}))
PY
}
echo "[1/2] 시작 템플릿 $LT"
lt_id=$(aws ec2 describe-launch-templates --launch-template-names $LT --query 'LaunchTemplates[0].LaunchTemplateId' --output text 2>/dev/null || true)
if [[ -n "$lt_id" && "$lt_id" != None ]]; then
  cur=$(aws ec2 describe-launch-template-versions --launch-template-id "$lt_id" --versions '$Default' --query 'LaunchTemplateVersions[0].LaunchTemplateData.[UserData,ImageId]' --output text)
  ami=${cur##*$'\t'}
  if [[ "${cur%%$'\t'*}" == "$ud64" ]]; then say "= 이미 있음 (변경 없음)"
  elif (( DRY )); then say "+ user-data가 달라 새 버전 예정"
  else ver=$(aws ec2 create-launch-template-version --launch-template-id "$lt_id" --source-version '$Default' --launch-template-data "$(make_data "$ami")" --query 'LaunchTemplateVersion.VersionNumber' --output text)
    aws ec2 modify-launch-template --launch-template-id "$lt_id" --default-version "$ver" >/dev/null; say "+ 새 버전 $ver"; fi
elif (( DRY )); then say "+ 만들 예정"
else
  ami=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Value --output text)
  aws ec2 create-launch-template --launch-template-name $LT --launch-template-data "$(make_data "$ami")" --tag-specifications "$(tag_spec launch-template $LT)" >/dev/null; say "+ 생성"
fi
echo "[2/2] Auto Scaling 그룹 $ASG (1/1/1, svc-private-a·b)"
exists=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].AutoScalingGroupName' --output text 2>/dev/null || true)
if [[ -n "$exists" && "$exists" != None ]]; then
  say "= 이미 있음 → 1/1/1로 맞춤 (down 이후 0이었다면 되살림)"
  (( DRY )) || aws autoscaling update-auto-scaling-group --auto-scaling-group-name $ASG --min-size 1 --desired-capacity 1 --max-size 1 --launch-template "LaunchTemplateName=$LT,Version=\$Default"
elif (( DRY )); then say "+ 만들 예정"
else aws autoscaling create-auto-scaling-group --auto-scaling-group-name $ASG --launch-template "LaunchTemplateName=$LT,Version=\$Default" \
  --min-size 1 --desired-capacity 1 --max-size 1 --vpc-zone-identifier "$SUBNET_SVC_PRIVATE_A,$SUBNET_SVC_PRIVATE_B" --health-check-type EC2 \
  --tags "Key=Name,Value=specbox-collector,PropagateAtLaunch=true" "Key=Project,Value=specbox,PropagateAtLaunch=true"; say "+ 생성"; fi
if (( DRY )); then echo "== DRY-RUN 끝"; exit 0; fi
echo "인스턴스 running·SSM Online 대기(최대 10분)…"
for i in $(seq 1 60); do
  id=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=specbox-collector" "Name=instance-state-name,Values=running" --query 'Reservations[0].Instances[0].InstanceId' --output text 2>/dev/null)
  [[ -n "$id" && "$id" != None ]] && [[ "$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$id" --query 'InstanceInformationList[0].PingStatus' --output text 2>/dev/null)" == "Online" ]] && break; sleep 10
done
sleep 150   # dnf·pip 설치와 타이머 등록이 끝날 때까지
echo; verify
