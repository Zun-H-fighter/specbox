#!/usr/bin/env bash
# SQS·SSM·SNS Interface Endpoint(시간당 과금)를 지운다. 다시 쓰려면 SQS는 up-storage.sh, SSM은 up-worker.sh, SNS는 up-sns.sh. 없으면 건너뛴다. S3 Gateway Endpoint는 무료라 둔다.
#   infra/down-endpoints.sh [--dry-run]
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"
for name in specbox-vpce-sqs-proc specbox-vpce-ssm-proc specbox-vpce-sns-proc; do
  id=$(q aws ec2 describe-vpc-endpoints --filters "Name=tag:Name,Values=$name" "Name=vpc-endpoint-state,Values=pending,available" --query 'VpcEndpoints[0].VpcEndpointId')
  if [[ -z "$id" ]]; then say "= $name 없음"
  elif (( DRY )); then say "- $name ($id) 삭제 예정"
  else aws ec2 delete-vpc-endpoints --vpc-endpoint-ids "$id" >/dev/null; say "- $name ($id) 삭제 요청"; fi
done
(( DRY )) && echo "== DRY-RUN 끝" || echo "✅ 정리됨(삭제 완료까지 몇 분 걸릴 수 있음)"
