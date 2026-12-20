#!/usr/bin/env bash
# AWS 데모 시나리오 e2e: ALB 주소로 접속 → 지원 등록 → 서류 업로드(S3 PUT) → SQS → Worker가 원본을 읽어 처리(큐가 비고 DLQ는 비어 있음) → 시험 서류 삭제.
#   infra/e2e.sh        (사용자 김정보(demo1@specbox.local)로 진행. 시드가 있어야 한다)
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
: "${ALB_DNS:?}" "${QUEUE_URL:?}" "${QUEUE_DLQ_URL:?}"
LOG="$INFRA_DIR/../docs/evidence/logs/P0-I8_e2e.txt"; exec > >(sed -u 's/[0-9]\{12\}/<account>/g' | tee "$LOG") 2>&1
count() { aws sqs get-queue-attributes --queue-url "$1" --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible ApproximateNumberOfMessagesDelayed --query 'sum(map(&to_number(@), values(Attributes)))' --output text; }
[[ "$(count "$QUEUE_URL")" == "0" && "$(count "$QUEUE_DLQ_URL")" == "0" ]] || { echo "❌ 큐가 비어 있지 않음 — 확인 후 다시 실행"; exit 1; }
uid=$(bash "$INFRA_DIR/run-on.sh" specbox-web "set -a; . /etc/specbox/web.env; set +a; cd /opt/specbox; runuser -u specbox --preserve-environment -- /opt/specbox/venv/bin/python -c \"from app.db import get_conn; c=get_conn(); cur=c.cursor(); cur.execute('SELECT id FROM users WHERE email=%s',['demo1@specbox.local']); print(cur.fetchone()['id'])\"" | grep -E '^[0-9]+$' | tail -1)
[[ "$uid" =~ ^[0-9]+$ ]] || { echo "❌ 시드 사용자를 못 찾음(uid=$uid) — 먼저 시드 실행"; exit 1; }
echo "== e2e $(date '+%H:%M:%S')  http://$ALB_DNS  (사용자 id $uid)"
out=$(cd "$INFRA_DIR/.." && .venv/bin/python -m scripts.e2e_aws "http://$ALB_DNS" "$uid" 2>&1) || rc=$?
echo "$out" | grep -v '^DOC_ID='
doc=$(grep '^DOC_ID=' <<<"$out" | cut -d= -f2)
[[ "${rc:-0}" == "0" ]] || { echo "❌ HTTP 단계 실패"; }
echo "-- Worker 처리 확인: 큐가 비고(2분 이내) DLQ에는 아무것도 없어야 한다"
okq=""; zeros=0; for i in $(seq 1 36); do sleep 5; j=$(count "$QUEUE_URL"); (( i % 3 == 0 )) && echo "     $(date +%H:%M:%S) jobs=$j dlq=$(count "$QUEUE_DLQ_URL")"; if [[ "$j" == "0" ]]; then zeros=$((zeros+1)); else zeros=0; fi; [[ "$zeros" -ge 6 ]] && { okq=1; break; }; done   # 집계 지연으로 잠깐 0일 수 있어 30초 연속 0이어야 통과
sleep 20; d=$(count "$QUEUE_DLQ_URL")
[[ -n "$okq" && "$d" == "0" ]] && echo "  ✅ process_document가 처리되어 큐에서 삭제됨, DLQ 0건 (Worker가 Processing 엔드포인트로 원본을 읽음)" || { echo "  ❌ 큐 jobs=$(count "$QUEUE_URL") dlq=$d"; rc=1; }
if [[ -n "$doc" ]]; then   # 시험 서류 정리(웹의 삭제 기능 사용)
  python3 - "http://$ALB_DNS" "$uid" "$doc" <<'PY'
import sys, requests
b, u, d = sys.argv[1:]
s = requests.Session(); s.post(f"{b}/users/select", data={"user_id": u}, timeout=10)
r = s.post(f"{b}/vault/{d}/delete", timeout=15); print(f"-- 시험 서류 {d} 삭제: HTTP {r.status_code}")
PY
fi
[[ "${rc:-0}" == "0" ]] && echo "✅ e2e 통과" || { echo "❌ e2e 실패"; exit 1; }
