#!/usr/bin/env bash
# NAT 경로·NAT 게이트웨이·Elastic IP를 지운다(과금 중단). 다시 쓰려면 up-nat.sh. 없으면 건너뛴다.
#   infra/down-nat.sh [--dry-run]
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"

RT=$(rt_id specbox-rt-svc-private)
if [[ -n "$RT" ]]; then
  have=$(q aws ec2 describe-route-tables --route-table-ids "$RT" --query "RouteTables[0].Routes[?DestinationCidrBlock=='0.0.0.0/0'].DestinationCidrBlock")
  if [[ -z "$have" ]]; then say "= 기본 경로 없음"
  elif (( DRY )); then say "- rt-svc-private 0.0.0.0/0 경로 삭제 예정"
  else aws ec2 delete-route --route-table-id "$RT" --destination-cidr-block 0.0.0.0/0; say "- 기본 경로 삭제"; fi
fi
nat=$(q aws ec2 describe-nat-gateways --filter "Name=tag:Name,Values=specbox-nat" "Name=state,Values=pending,available" --query 'NatGateways[0].NatGatewayId')
if [[ -z "$nat" ]]; then say "= NAT 없음"
elif (( DRY )); then say "- NAT $nat 삭제 예정"
else
  aws ec2 delete-nat-gateway --nat-gateway-id "$nat" >/dev/null; say "- NAT 삭제 요청, 삭제 완료 대기 중…"
  aws ec2 wait nat-gateway-deleted --nat-gateway-ids "$nat"
fi
alloc=$(q aws ec2 describe-addresses --filters "Name=tag:Name,Values=specbox-nat-eip" --query 'Addresses[0].AllocationId')
if [[ -z "$alloc" ]]; then say "= Elastic IP 없음"
elif (( DRY )); then say "- Elastic IP $alloc 해제 예정"
else aws ec2 release-address --allocation-id "$alloc"; say "- Elastic IP 해제"; fi
(( DRY )) && echo "== DRY-RUN 끝" || echo "✅ NAT 관련 리소스 정리됨"
