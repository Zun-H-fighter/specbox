#!/usr/bin/env bash
# P0-I5: Web — 대상 그룹(/health) + ALB(80) + 시작 템플릿(AL2023·t3.micro·sg-web·LabInstanceProfile·user-data) + ASG(최소·희망 2, 최대 4, svc-private-a·b)
#   infra/up-web.sh --dry-run | (실행) | --verify
# 선행: up-network.sh, up-storage.sh, up-rds.sh, up-nat.sh(Service private의 dnf/pip 설치용 NAT), deploy.sh(코드 업로드; 없으면 여기서 올린다)
# ⚠ 시간당 과금: ALB, EC2 2대(+NAT). 끝내려면 infra/down-web.sh (+ down-nat.sh)
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
for v in VPC_SVC SUBNET_SVC_PUBLIC_A SUBNET_SVC_PUBLIC_B SUBNET_SVC_PRIVATE_A SUBNET_SVC_PRIVATE_B SG_ALB SG_WEB RT_SVC_PRIVATE BUCKET_SUFFIX QUEUE_URL; do
  [[ -n "${!v:-}" ]] || { echo "❌ $v 없음 — 먼저 up-network.sh / up-storage.sh 를 실행하세요"; exit 1; }
done
B_POST="specbox-postings-$BUCKET_SUFFIX"; B_ORIG="specbox-originals-$BUCKET_SUFFIX"
ALB=specbox-alb; TG=specbox-web-tg; LT=specbox-web-lt; ASG=specbox-web-asg

alb_arn() { aws elbv2 describe-load-balancers --names $ALB --query 'LoadBalancers[0].LoadBalancerArn' --output text 2>/dev/null || true; }
tg_arn()  { aws elbv2 describe-target-groups --names $TG --query 'TargetGroups[0].TargetGroupArn' --output text 2>/dev/null || true; }
healthy() { aws elbv2 describe-target-health --target-group-arn "$1" --query 'length(TargetHealthDescriptions[?TargetHealth.State==`healthy`])' --output text 2>/dev/null || echo 0; }
nat_route() { q aws ec2 describe-route-tables --route-table-ids "$RT_SVC_PRIVATE" --query "RouteTables[0].Routes[?DestinationCidrBlock=='0.0.0.0/0'].NatGatewayId"; }

verify() {
  local bad=0; ok() { echo "  ✅ $1"; }; ng() { echo "  ❌ $1"; bad=1; }
  echo "== 설계 점검"
  local a t dns n desired mn mx
  a=$(alb_arn); t=$(tg_arn)
  [[ -n "$a" && "$a" != None ]] && dns=$(aws elbv2 describe-load-balancers --load-balancer-arns "$a" --query 'LoadBalancers[0].DNSName' --output text)
  [[ -n "${dns:-}" ]] && ok "ALB 있음 (인터넷 연결, 80)" || ng "ALB 없음"
  read -r mn desired mx <<<"$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].[MinSize,DesiredCapacity,MaxSize]' --output text 2>/dev/null || echo '0 0 0')"
  [[ "$mn $desired $mx" == "2 2 4" ]] && ok "ASG 최소 2 / 희망 2 / 최대 4" || ng "ASG 크기 $mn/$desired/$mx"
  n=$(healthy "${t:-x}")
  [[ "$n" -ge 2 ]] && ok "대상 그룹 healthy $n개" || ng "대상 그룹 healthy $n개 (기대 2)"
  local pub; pub=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=specbox-web" "Name=instance-state-name,Values=running,pending" --query 'Reservations[].Instances[].PublicIpAddress' --output text)
  [[ -z "$pub" ]] && ok "Web 인스턴스에 공인 IP 없음(private)" || ng "공인 IP가 있는 Web 인스턴스: $pub"
  if [[ -n "${dns:-}" ]]; then
    local code body; code=$(curl -s -o /tmp/specbox_health.json -w '%{http_code}' --max-time 10 "http://$dns/health" || echo 000); body=$(cat /tmp/specbox_health.json 2>/dev/null); rm -f /tmp/specbox_health.json
    [[ "$code" == "200" && "$body" == *'"db":"ok"'* ]] && ok "ALB 주소 /health → 200 (DB 연결 확인 포함)" || ng "ALB /health → $code $body"
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "http://$dns/users" || echo 000)
    [[ "$code" == "200" ]] && ok "ALB 주소 /users → 200" || ng "ALB /users → $code"
  fi
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}
if (( VERIFY_ONLY )); then verify; exit $?; fi
(( DRY )) && echo "== DRY-RUN: 읽기 전용 조회만 합니다." || echo "== Web 생성 (리전 $AWS_DEFAULT_REGION)"

echo "[0/6] 선행 확인"
if [[ -z "$(nat_route)" ]]; then
  if (( DRY )); then say "+ NAT 경로가 없음 → 실제 실행 때 먼저 infra/up-nat.sh 를 실행해야 함 (시간당 과금)"
  else echo "❌ rt-svc-private에 NAT 경로가 없습니다. Web 인스턴스가 dnf/pip를 못 합니다 → 먼저 bash infra/up-nat.sh"; exit 1; fi
else say "= NAT 경로 있음"; fi
if aws s3api head-object --bucket "$B_POST" --key deploy/specbox.tar.gz >/dev/null 2>&1; then say "= deploy/specbox.tar.gz 있음"
elif (( DRY )); then say "+ 코드 묶음이 아직 없음 → 실제 실행 때 deploy.sh --no-refresh 로 올림"
else bash "$INFRA_DIR/deploy.sh" --no-refresh; fi
for p in /specbox/db_host /specbox/db_password; do
  aws ssm get-parameter --name $p --query Parameter.Type --output text >/dev/null 2>&1 && say "= SSM $p 있음" || { echo "❌ SSM $p 없음 — 먼저 up-rds.sh"; exit 1; }
done

echo "[1/6] 대상 그룹 $TG (HTTP 8000, 헬스체크 /health)"
t=$(tg_arn)
if [[ -n "$t" && "$t" != None ]]; then say "= 이미 있음"
elif (( DRY )); then say "+ 만들 예정 (간격 15초, 정상 2회, 비정상 2회, 기대 코드 200)"; t="(new:tg)"
else
  t=$(aws elbv2 create-target-group --name $TG --protocol HTTP --port 8000 --vpc-id "$VPC_SVC" --target-type instance \
      --health-check-protocol HTTP --health-check-path /health --health-check-interval-seconds 15 --health-check-timeout-seconds 5 \
      --healthy-threshold-count 2 --unhealthy-threshold-count 2 --matcher HttpCode=200 --tags Key=Project,Value=specbox \
      --query 'TargetGroups[0].TargetGroupArn' --output text); say "+ 생성"
fi
save TG_ARN "$t"

echo "[2/6] ALB $ALB (인터넷 연결, svc-public-a·b, sg-alb)"
a=$(alb_arn)
if [[ -n "$a" && "$a" != None ]]; then say "= 이미 있음"
elif (( DRY )); then say "+ 만들 예정 (시간당 과금)"; a="(new:alb)"
else
  a=$(aws elbv2 create-load-balancer --name $ALB --type application --scheme internet-facing --subnets "$SUBNET_SVC_PUBLIC_A" "$SUBNET_SVC_PUBLIC_B" \
      --security-groups "$SG_ALB" --tags Key=Project,Value=specbox --query 'LoadBalancers[0].LoadBalancerArn' --output text)
  say "+ 생성, active 대기 중…"; aws elbv2 wait load-balancer-available --load-balancer-arns "$a"
fi
save ALB_ARN "$a"
if ! is_new "$a"; then
  ALB_DNS=$(aws elbv2 describe-load-balancers --load-balancer-arns "$a" --query 'LoadBalancers[0].DNSName' --output text); save ALB_DNS "$ALB_DNS"
else ALB_DNS="(new-alb-dns)"; fi

echo "[3/6] 리스너 80 → $TG"
if is_new "$a" || is_new "$t"; then say "+ ALB·대상 그룹이 만들어진 뒤 연결 예정"
else
  l=$(aws elbv2 describe-listeners --load-balancer-arn "$a" --query 'Listeners[?Port==`80`].ListenerArn' --output text)
  if [[ -n "$l" ]]; then say "= 이미 있음"
  elif (( DRY )); then say "+ 만들 예정"
  else aws elbv2 create-listener --load-balancer-arn "$a" --protocol HTTP --port 80 --default-actions "Type=forward,TargetGroupArn=$t" >/dev/null; say "+ 생성"; fi
fi

echo "[4/6] 시작 템플릿 $LT (AL2023, t3.micro, sg-web, LabInstanceProfile, IMDSv2 필수)"
ud=$(python3 - "$INFRA_DIR/user-data-web.sh.tmpl" "$B_POST" "$B_ORIG" "$QUEUE_URL" "http://$ALB_DNS" <<'PY'
import base64, sys
t = open(sys.argv[1], encoding="utf-8").read()
for k, v in zip(("__POSTINGS_BUCKET__", "__ORIGINALS_BUCKET__", "__QUEUE_URL__", "__APP_BASE_URL__"), sys.argv[2:]):
    t = t.replace(k, v)
assert "__" not in t.replace("__init__", ""), "치환되지 않은 자리표시자"
print(base64.b64encode(t.encode()).decode())
PY
)
lt_id=$(aws ec2 describe-launch-templates --launch-template-names $LT --query 'LaunchTemplates[0].LaunchTemplateId' --output text 2>/dev/null || true)
make_data() {  # AMI
  python3 - "$1" "$ud" "$SG_WEB" <<'PY'
import json, sys
ami, ud, sg = sys.argv[1:]
print(json.dumps({"ImageId": ami, "InstanceType": "t3.micro", "IamInstanceProfile": {"Name": "LabInstanceProfile"},
  "SecurityGroupIds": [sg], "UserData": ud,
  "MetadataOptions": {"HttpTokens": "required", "HttpEndpoint": "enabled", "HttpPutResponseHopLimit": 2},
  "TagSpecifications": [{"ResourceType": "instance", "Tags": [{"Key": "Name", "Value": "specbox-web"}, {"Key": "Project", "Value": "specbox"}]}]}))
PY
}
if [[ -n "$lt_id" && "$lt_id" != None ]]; then
  cur_ud=$(aws ec2 describe-launch-template-versions --launch-template-id "$lt_id" --versions '$Default' --query 'LaunchTemplateVersions[0].LaunchTemplateData.UserData' --output text)
  ami=$(aws ec2 describe-launch-template-versions --launch-template-id "$lt_id" --versions '$Default' --query 'LaunchTemplateVersions[0].LaunchTemplateData.ImageId' --output text)
  if [[ "$cur_ud" == "$ud" ]]; then say "= 이미 있음 (user-data 변경 없음)"
  elif (( DRY )); then say "+ user-data가 달라져 새 버전을 만들 예정"
  else
    ver=$(aws ec2 create-launch-template-version --launch-template-id "$lt_id" --source-version '$Default' \
          --launch-template-data "$(make_data "$ami")" --query 'LaunchTemplateVersion.VersionNumber' --output text)
    aws ec2 modify-launch-template --launch-template-id "$lt_id" --default-version "$ver" >/dev/null; say "+ 새 버전 $ver 을 기본으로 (user-data 변경)"
  fi
elif (( DRY )); then say "+ 만들 예정 (AMI는 AL2023 최신)"
else
  ami=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Value --output text)
  lt_id=$(aws ec2 create-launch-template --launch-template-name $LT --launch-template-data "$(make_data "$ami")" \
          --tag-specifications "$(tag_spec launch-template $LT)" --query 'LaunchTemplate.LaunchTemplateId' --output text); say "+ 생성"
fi

echo "[5/6] Auto Scaling 그룹 $ASG (최소·희망 2, 최대 4, svc-private-a·b, ELB 헬스체크)"
exists=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names $ASG --query 'AutoScalingGroups[0].AutoScalingGroupName' --output text 2>/dev/null || true)
if [[ -n "$exists" && "$exists" != None ]]; then
  say "= 이미 있음 → 크기를 2/2/4로 맞춤"
  (( DRY )) || aws autoscaling update-auto-scaling-group --auto-scaling-group-name $ASG --min-size 2 --desired-capacity 2 --max-size 4 \
      --health-check-type ELB --health-check-grace-period 300 --launch-template "LaunchTemplateName=$LT,Version=\$Default"
elif (( DRY )); then say "+ 만들 예정"
elif is_new "$t"; then say "❌ 대상 그룹 없음"; exit 1
else
  aws autoscaling create-auto-scaling-group --auto-scaling-group-name $ASG --launch-template "LaunchTemplateName=$LT,Version=\$Default" \
    --min-size 2 --desired-capacity 2 --max-size 4 --vpc-zone-identifier "$SUBNET_SVC_PRIVATE_A,$SUBNET_SVC_PRIVATE_B" \
    --target-group-arns "$t" --health-check-type ELB --health-check-grace-period 300 \
    --tags "Key=Name,Value=specbox-web,PropagateAtLaunch=true" "Key=Project,Value=specbox,PropagateAtLaunch=true"
  say "+ 생성"
fi

echo "[6/6] 대상 그룹 healthy 2개 대기 (부팅에 5~8분: dnf·pip 설치, 스키마 적용)"
if (( DRY )); then echo "== DRY-RUN 끝"; exit 0; fi
for i in $(seq 1 60); do n=$(healthy "$t"); [[ "$n" -ge 2 ]] && break; sleep 15; done
say "healthy $n개"
echo; verify
echo; echo "접속 주소: http://$ALB_DNS"
