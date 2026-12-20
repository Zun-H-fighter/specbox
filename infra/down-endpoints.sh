#!/usr/bin/env bash
# SQS Interface Endpoint(시간당 과금)를 지운다. 다시 쓰려면 up-storage.sh. 없으면 건너뛴다. S3 Gateway Endpoint는 무료라 둔다.
#   infra/down-endpoints.sh [--dry-run]
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"
id=$(q aws ec2 describe-vpc-endpoints --filters "Name=tag:Name,Values=specbox-vpce-sqs-proc" "Name=vpc-endpoint-state,Values=pending,available" --query 'VpcEndpoints[0].VpcEndpointId')
if [[ -z "$id" ]]; then say "= SQS Interface Endpoint 없음"
elif (( DRY )); then say "- SQS Interface Endpoint $id 삭제 예정"
else aws ec2 delete-vpc-endpoints --vpc-endpoint-ids "$id" >/dev/null; say "- SQS Interface Endpoint $id 삭제 요청"; fi
(( DRY )) && echo "== DRY-RUN 끝" || echo "✅ 정리됨(삭제 완료까지 몇 분 걸릴 수 있음)"
