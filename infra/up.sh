#!/usr/bin/env bash
# P0-I9: 내린 것(down.sh)을 복원하고 점검한다. 이미 떠 있는 것은 건너뛴다. 소요 20~30분(RDS 시작·NAT·ALB·부팅).
#   infra/up.sh [--dry-run]
# 순서: 네트워크(있으면 건너뜀) → 저장소·큐·SQS 엔드포인트 → RDS 시작 → NAT → 코드 묶음 확인 → Web(ALB·ASG) → Worker(SSM 엔드포인트·ASG) → 수집기 → Worker 스케일링
# ⚠ ALB를 새로 만들면 접속 주소가 바뀐다(끝에 출력). Web·Worker의 user-data가 새 주소를 쓰도록 시작 템플릿이 새 버전으로 갱신된다.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"; flag=(); (( DRY )) && flag=(--dry-run)
echo "== 복원 시작 $(date '+%H:%M:%S') $( (( DRY )) && echo '(DRY-RUN)')"
step() { echo; echo "######## $1"; shift; "$@"; }
step "1/9 네트워크"     bash "$INFRA_DIR/up-network.sh" "${flag[@]}"
step "2/9 저장소·큐"    bash "$INFRA_DIR/up-storage.sh" "${flag[@]}"
step "3/9 RDS 시작"     bash "$INFRA_DIR/up-rds.sh" "${flag[@]}"
step "4/9 NAT"          bash "$INFRA_DIR/up-nat.sh" "${flag[@]}"
step "5/9 코드 묶음"    bash "$INFRA_DIR/deploy.sh" --no-refresh "${flag[@]}"
step "6/9 Web"          bash "$INFRA_DIR/up-web.sh" "${flag[@]}"
step "7/9 SNS(토픽·엔드포인트)·DLQ 알람" bash -c 'bash "$1/up-sns.sh" "${@:2}" && bash "$1/up-alarm.sh" "${@:2}"' _ "$INFRA_DIR" "${flag[@]}"
step "8/9 Worker·수집기" bash -c 'bash "$1/up-worker.sh" "${@:2}" && bash "$1/up-collector.sh" "${@:2}"' _ "$INFRA_DIR" "${flag[@]}"
step "9/9 Worker 스케일링(예약·대상 추적)" bash "$INFRA_DIR/up-scaling.sh" "${flag[@]}"
echo
if (( DRY )); then echo "== DRY-RUN 끝"; else
  [[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
  echo "== 복원 끝 $(date '+%H:%M:%S')   접속 주소: http://${ALB_DNS:-?}"
  echo "   확인: bash infra/e2e.sh   (침해 가정 테스트: bash infra/verify.sh)"
fi
