#!/usr/bin/env bash
# infra 스크립트 공용 함수. 첫 명령으로 가드(common.sh)를 source 한다(이미 통과했으면 common.sh가 다시 확인하지 않는다).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE_FILE="$INFRA_DIR/state.env"      # 리소스 ID 기록(git 제외). 없어도 이름 태그로 다시 찾는다.
DRY=0; VERIFY_ONLY=0; SG_CIDR_FALLBACK=0

parse_flags() {
  local a
  for a in "$@"; do
    case "$a" in
      --dry-run) DRY=1 ;;
      --verify) VERIFY_ONLY=1 ;;
      --sg-cidr-fallback) SG_CIDR_FALLBACK=1 ;;
      *) echo "알 수 없는 옵션: $a (--dry-run | --verify | --sg-cidr-fallback)"; exit 1 ;;
    esac
  done
}

say() { echo "  $*"; }
is_new() { [[ "$1" == "(new:"* ]]; }                       # dry-run에서 아직 없는 리소스의 자리표시자
tag_spec() { echo "ResourceType=$1,Tags=[{Key=Name,Value=$2},{Key=Project,Value=specbox}]"; }

# 조회 결과를 텍스트로. 결과 없음("None")은 빈 문자열로.
q() { local o; o=$("$@" --output text); [[ "$o" == "None" ]] && o=""; printf '%s' "$o"; }

# state.env에 KEY=VALUE 기록(같은 키는 교체). dry-run과 자리표시자는 기록하지 않는다.
save() {
  if (( DRY )) || is_new "$2"; then return 0; fi
  touch "$STATE_FILE"
  { grep -v "^$1=" "$STATE_FILE" || true; echo "$1=$2"; } > "$STATE_FILE.tmp"
  mv "$STATE_FILE.tmp" "$STATE_FILE"
}

# 이름 태그로 리소스 ID 찾기 (이미 있으면 건너뛰기 위한 조회)
tagf() { echo "Name=tag:Name,Values=$1" "Name=tag:Project,Values=specbox"; }
vpc_id()    { q aws ec2 describe-vpcs --filters $(tagf "$1") --query 'Vpcs[0].VpcId'; }
subnet_id() { q aws ec2 describe-subnets --filters $(tagf "$1") --query 'Subnets[0].SubnetId'; }
igw_id()    { q aws ec2 describe-internet-gateways --filters $(tagf "$1") --query 'InternetGateways[0].InternetGatewayId'; }
rt_id()     { q aws ec2 describe-route-tables --filters $(tagf "$1") --query 'RouteTables[0].RouteTableId'; }
pcx_id()    { q aws ec2 describe-vpc-peering-connections --filters $(tagf "$1") "Name=status-code,Values=pending-acceptance,active,provisioning" --query 'VpcPeeringConnections[0].VpcPeeringConnectionId'; }
sg_id()     { q aws ec2 describe-security-groups --filters "Name=group-name,Values=$1" "Name=tag:Project,Values=specbox" --query 'SecurityGroups[0].GroupId'; }
