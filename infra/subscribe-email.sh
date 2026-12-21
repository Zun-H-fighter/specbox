#!/usr/bin/env bash
# 알림 토픽(specbox-alerts)에 이메일을 구독시킨다. **사람이 직접 실행**한다(메일 주소를 입력받아 AWS로만 보낸다).
#   bash infra/subscribe-email.sh
# 실행 뒤 그 주소로 'AWS Notification - Subscription Confirmation' 메일이 오면(스팸함 포함) 'Confirm subscription'을 클릭해야 구독이 시작된다.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
t=$(aws sns list-topics --query "Topics[?ends_with(TopicArn, ':specbox-alerts')].TopicArn | [0]" --output text)
[[ -n "$t" && "$t" != None ]] || { echo "❌ 토픽이 없음 → bash infra/up-sns.sh"; exit 1; }
read -r -p "알림 받을 이메일 주소: " EMAIL
[[ "$EMAIL" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]] || { echo "❌ 이메일 형식이 아님"; exit 1; }
aws sns subscribe --topic-arn "$t" --protocol email --notification-endpoint "$EMAIL" --query SubscriptionArn --output text >/dev/null
echo "✅ 구독 요청을 보냈습니다. 받은편지함(스팸함 포함)에서 Confirm subscription 링크를 클릭하세요."
echo "   확인: bash infra/up-sns.sh --verify   ('확인 완료된 구독 1개'가 나오면 끝)"
