#!/usr/bin/env bash
# RDS를 중지한다(과금 절감). 삭제하지 않는다 — 데이터 유지. 다시 쓰려면 up-rds.sh(중지 상태면 시작).
# ⚠ 랩/RDS는 중지 7일 뒤 자동으로 다시 시작된다.
#   infra/down-rds.sh [--dry-run]
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"
st=$(q aws rds describe-db-instances --db-instance-identifier specbox-db --query 'DBInstances[0].DBInstanceStatus' 2>/dev/null || true)
case "$st" in
  "") say "= RDS 없음" ;;
  stopped|stopping) say "= 이미 $st" ;;
  available) if (( DRY )); then say "- specbox-db 중지 예정"; else aws rds stop-db-instance --db-instance-identifier specbox-db >/dev/null; say "- 중지 요청"; fi ;;
  *) say "= 상태 $st 에서는 중지할 수 없음. 잠시 뒤 다시 실행하세요" ;;
esac
(( DRY )) && echo "== DRY-RUN 끝" || echo "✅ 끝"
