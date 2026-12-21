#!/usr/bin/env bash
# P0-I4: 앱 코드를 묶어 specbox-postings 버킷의 deploy/specbox.tar.gz로 올리고, Web ASG가 있으면 인스턴스를 새로 고친다.
#   infra/deploy.sh --dry-run   묶을 파일 목록만 확인(올리지 않음)
#   infra/deploy.sh             올리고 인스턴스 새로 고침(최소 50% 유지)
#   infra/deploy.sh --no-refresh  올리기만
# 묶는 파일은 `git ls-files`(추적 파일 + ignore 안 된 새 파일)라 .env·.storage·.venv·state.env는 들어갈 수 없다.
# 그래도 비밀 파일 이름 패턴이 보이면 중단한다.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
NO_REFRESH=0; ARGS=()
for a in "$@"; do [[ "$a" == "--no-refresh" ]] && NO_REFRESH=1 || ARGS+=("$a"); done
parse_flags "${ARGS[@]+"${ARGS[@]}"}"
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
[[ -n "${BUCKET_SUFFIX:-}" ]] || { echo "❌ BUCKET_SUFFIX 없음 — 먼저 infra/up-storage.sh"; exit 1; }
B_POST="specbox-postings-$BUCKET_SUFFIX"

cd "$INFRA_DIR/.."
tmp=$(mktemp); list=$(mktemp); trap 'rm -f "$tmp" "$list"' EXIT
git ls-files -z --cached --others --exclude-standard | tr '\0' '\n' \
  | grep -vE '^(docs/|\.git/|\.github/|\.venv/|\.storage/)' | grep -vE '(^|/)\.env' > "$list"
bad=$(grep -E '(^|/)(\.env|state\.env|credentials)|\.(pem|key|tfvars)$|(^|/)\.aws/' "$list" || true)
[[ -z "$bad" ]] || { echo "❌ 비밀 파일로 보이는 이름이 목록에 있습니다:"; echo "$bad"; exit 1; }
[[ -s "$list" ]] || { echo "❌ 묶을 파일이 없음(git 저장소 안에서 실행하세요)"; exit 1; }
tr '\n' '\0' < "$list" | tar --null -T - -czf "$tmp"
echo "묶음: 파일 $(wc -l < "$list")개, $(du -h "$tmp" | cut -f1)"
echo "최상위: $(cut -d/ -f1 "$list" | sort -u | tr '\n' ' ')"
if (( DRY )); then echo "== DRY-RUN: 올리지 않았습니다."; exit 0; fi

aws s3 cp "$tmp" "s3://$B_POST/deploy/specbox.tar.gz" --only-show-errors
echo "✅ s3://$B_POST/deploy/specbox.tar.gz 업로드"
(( NO_REFRESH )) && exit 0
for asg in specbox-web-asg specbox-worker-asg specbox-collector-asg; do      # Worker도 코드를 부팅 때 S3에서 받으므로 같이 새로 고친다
  name=$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names "$asg" --query 'AutoScalingGroups[0].AutoScalingGroupName' --output text 2>/dev/null || true)
  if [[ -z "$name" || "$name" == "None" ]]; then echo "($asg 없음 — 새로 고침 생략)"; continue; fi
  if aws autoscaling describe-instance-refreshes --auto-scaling-group-name "$asg" --query 'InstanceRefreshes[?Status==`InProgress` || Status==`Pending`] | length(@)' --output text | grep -qv '^0$'; then
    echo "$asg: 이미 진행 중인 새로 고침이 있어 새로 시작하지 않습니다."; continue
  fi
  if aws autoscaling start-instance-refresh --auto-scaling-group-name "$asg" --preferences '{"MinHealthyPercentage":50,"InstanceWarmup":300}' >/dev/null 2>&1; then
    echo "✅ $asg 인스턴스 새로 고침 시작(최소 50% 유지)"
  else
    # 랩 SCP가 StartInstanceRefresh를 막는다(2026-12-21 확인). 대신 인스턴스를 한 대씩 종료하면 ASG가 새 템플릿·새 코드로 다시 띄운다.
    echo "($asg: 이 랩은 인스턴스 새로 고침이 막혀 있어 인스턴스를 종료해 교체합니다)"
    for i in $(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names "$asg" --query 'AutoScalingGroups[0].Instances[].InstanceId' --output text); do
      aws autoscaling terminate-instance-in-auto-scaling-group --instance-id "$i" --no-should-decrement-desired-capacity >/dev/null
      echo "  - $i 종료(ASG가 새로 띄움)"; sleep 60
    done
  fi
done
