#!/usr/bin/env bash
# infra/ 스크립트 공통 안전장치 — 모든 infra/*.sh 맨 위에서 source 한다 (CLAUDE.md 4절).
#   source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
# 1) AWS_PROFILE=specbox만 쓴다. default 프로필은 사용자의 개인 계정이라 절대 쓰지 않는다.
# 2) 시작할 때 voclabs 역할(AWS Academy 랩)인지 확인하고 아니면 종료한다.
set -euo pipefail

# 같은 프로세스에서 이미 통과했으면(lib.sh가 다시 source 하는 경우) 다시 확인하지 않는다
if [[ "${SPECBOX_GUARD_OK:-}" == "1" && "${AWS_PROFILE:-}" == "specbox" ]]; then return 0 2>/dev/null || true; fi

if [[ -n "${AWS_PROFILE:-}" && "${AWS_PROFILE}" != "specbox" ]]; then
  echo "❌ AWS_PROFILE=specbox만 허용합니다 (현재: ${AWS_PROFILE})"; exit 1
fi
export AWS_PROFILE=specbox
# 환경변수 자격증명은 프로필보다 우선하므로 지운다 (개인 계정 키가 환경에 남아 있어도 쓰이지 않게)
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_DEFAULT_REGION=us-east-1 AWS_REGION=us-east-1      # 랩은 us-east-1만

ARN=$(aws sts get-caller-identity --query Arn --output text 2>/dev/null) || {
  echo "❌ 자격증명 확인 실패 — 랩이 시작됐는지, 세션이 만료되지 않았는지, specbox 프로필에 최신 키가 있는지 확인하세요"; exit 1; }
[[ "$ARN" == *"assumed-role/voclabs"* ]] || { echo "❌ 랩 계정 아님: $ARN"; exit 1; }
SPECBOX_GUARD_OK=1      # export 하지 않는다: 같은 프로세스 안에서만 유효(자식·바깥 셸로 새지 않게)
