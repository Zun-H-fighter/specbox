#!/usr/bin/env bash
# NAT 게이트웨이 + Elastic IP를 만들고 rt-svc-private의 기본 경로를 NAT로 건다. **시간당 과금** — 안 쓸 때는 down-nat.sh.
# Processing VPC에는 NAT를 만들지 않는다(설계). NAT는 Service VPC의 svc-public-a에 둔다.
#   infra/up-nat.sh [--dry-run]
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"

SUBNET=$(subnet_id specbox-svc-public-a); RT=$(rt_id specbox-rt-svc-private)
[[ -n "$SUBNET" && -n "$RT" ]] || { echo "❌ 먼저 infra/up-network.sh 를 실행하세요 (svc-public-a / rt-svc-private 없음)"; exit 1; }

nat=$(q aws ec2 describe-nat-gateways --filter "Name=tag:Name,Values=specbox-nat" "Name=state,Values=pending,available" --query 'NatGateways[0].NatGatewayId')
if [[ -n "$nat" ]]; then say "= NAT specbox-nat ($nat) 이미 있음"
elif (( DRY )); then
  say "+ Elastic IP specbox-nat-eip 할당 예정"; say "+ NAT specbox-nat 을 svc-public-a 에 만들 예정 (시간당 과금)"
else
  alloc=$(q aws ec2 describe-addresses --filters "Name=tag:Name,Values=specbox-nat-eip" --query 'Addresses[0].AllocationId')
  if [[ -z "$alloc" ]]; then
    alloc=$(aws ec2 allocate-address --domain vpc --tag-specifications "$(tag_spec elastic-ip specbox-nat-eip)" --query AllocationId --output text)
    say "+ Elastic IP 할당 ($alloc)"
  fi
  nat=$(aws ec2 create-nat-gateway --subnet-id "$SUBNET" --allocation-id "$alloc" \
        --tag-specifications "$(tag_spec natgateway specbox-nat)" --query NatGateway.NatGatewayId --output text)
  say "+ NAT 생성 요청 ($nat), available 대기 중…"
  aws ec2 wait nat-gateway-available --nat-gateway-ids "$nat"
fi
save NAT_ID "${nat:-(new:nat)}"

have=$(q aws ec2 describe-route-tables --route-table-ids "$RT" --query "RouteTables[0].Routes[?DestinationCidrBlock=='0.0.0.0/0'].NatGatewayId")
if [[ -n "$have" ]]; then say "= rt-svc-private 0.0.0.0/0 → NAT 이미 있음"
elif (( DRY )); then say "+ rt-svc-private 0.0.0.0/0 → NAT 경로 예정"
else aws ec2 create-route --route-table-id "$RT" --destination-cidr-block 0.0.0.0/0 --nat-gateway-id "$nat" >/dev/null; say "+ rt-svc-private 0.0.0.0/0 → NAT"; fi
(( DRY )) && echo "== DRY-RUN 끝" || echo "✅ NAT 준비됨. 끝나면 infra/down-nat.sh 로 지우세요(시간당 과금)."
