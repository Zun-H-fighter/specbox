#!/usr/bin/env bash
# 시연용: 지원 건 하나의 오늘 발송 대상 알림을 지금 보낸다(send_notifications 작업을 큐에 넣음 → Worker가 SNS로 발행).
#   bash infra/demo-send-notify.sh <지원 건 id>      (지원 건 id는 체크리스트 화면 주소 /applications/<id> 의 숫자)
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
id="${1:-}"; [[ "$id" =~ ^[0-9]+$ ]] || { echo "사용법: bash infra/demo-send-notify.sh <지원 건 id(숫자)>"; exit 1; }
bash "$(dirname "${BASH_SOURCE[0]}")/run-on.sh" specbox-web "set -a; . /etc/specbox/web.env; set +a; cd /opt/specbox; PYTHONPATH=/opt/specbox runuser -u specbox --preserve-environment -- /opt/specbox/venv/bin/python -c \"from common.jobs_queue import send_job; send_job('send_notifications', {'application_id': $id, 'force': True}); print('send_notifications 요청함')\"" 2>&1 | tail -2
echo "→ 약 10~30초 뒤 메일함(스팸함 포함)에 알림 메일이 옵니다. 같은 알림은 한 번만 발송됩니다(중복 방지)."
