#!/usr/bin/env bash
# 랩 계정 확인만 하고 끝낸다(리소스를 만들지 않는다). 세션 이름·계정 번호는 출력하지 않는다.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
echo "✅ 랩 계정 확인됨 (역할 voclabs, 프로필 ${AWS_PROFILE}, 리전 ${AWS_DEFAULT_REGION})"
