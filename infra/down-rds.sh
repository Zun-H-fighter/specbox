#!/usr/bin/env bash
# RDS를 중지한다(과금 절감). 삭제하지 않는다 — 데이터 유지. 다시 쓰려면 up-rds.sh(중지 상태면 시작).
# ⚠ 랩/RDS는 중지 7일 뒤 자동으로 다시 시작된다.
#   infra/down-rds.sh [--dry-run]
#   infra/down-rds.sh --delete [--dry-run]   # 최종 스냅샷(specbox-db-final-<시각>)을 만들며 인스턴스를 삭제 → 7일 자동 재시작 없음.
#                                            # 복원: up-rds.sh 가 인스턴스가 없으면 최신 스냅샷에서 되살린다(접속 주소는 바뀌고 SSM에 다시 기록).
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
DELETE=0; args=()
for a in "$@"; do [[ "$a" == "--delete" ]] && DELETE=1 || args+=("$a"); done
parse_flags "${args[@]}"
st=$(q aws rds describe-db-instances --db-instance-identifier specbox-db --query 'DBInstances[0].DBInstanceStatus' 2>/dev/null || true)
if (( DELETE )); then
  case "$st" in
    "") say "= RDS 없음" ;;
    stopping|creating|modifying|backing-up) say "= 상태 $st — 끝난 뒤 다시 실행하세요"; exit 1 ;;
    *)
      snap="specbox-db-final-$(date +%Y%m%d-%H%M%S)"
      if (( DRY )); then say "- specbox-db 를 스냅샷 $snap 을 남기고 삭제할 예정"
      else
        aws rds delete-db-instance --db-instance-identifier specbox-db --final-db-snapshot-identifier "$snap" --no-delete-automated-backups >/dev/null
        say "- 삭제 요청(최종 스냅샷 $snap). 스냅샷 생성 확인: aws rds describe-db-snapshots --db-snapshot-identifier $snap"
      fi ;;
  esac
  (( DRY )) && echo "== DRY-RUN 끝" || echo "✅ 끝"; exit 0
fi
case "$st" in
  "") say "= RDS 없음" ;;
  stopped|stopping) say "= 이미 $st" ;;
  available) if (( DRY )); then say "- specbox-db 중지 예정"; else aws rds stop-db-instance --db-instance-identifier specbox-db >/dev/null; say "- 중지 요청"; fi ;;
  *) say "= 상태 $st 에서는 중지할 수 없음. 잠시 뒤 다시 실행하세요" ;;
esac
(( DRY )) && echo "== DRY-RUN 끝" || echo "✅ 끝"
