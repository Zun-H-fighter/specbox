#!/usr/bin/env bash
# 공공데이터포털 API 키를 SSM SecureString(/specbox/data_go_kr_key)에 저장한다. **사람이 직접 실행**한다(키를 화면·기록에 남기지 않으려고 입력을 숨김).
#   bash infra/put-api-key.sh        (.env의 DATA_GO_KR_KEY 값을 복사해 붙여넣기. 이미 있으면 덮어쓸지 묻는다)
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
P=/specbox/data_go_kr_key
if aws ssm get-parameter --name "$P" --query Parameter.Type --output text >/dev/null 2>&1; then
  read -r -p "이미 있습니다. 덮어쓸까요? [y/N] " yn; [[ "$yn" == "y" ]] || { echo "그대로 둡니다"; exit 0; }
fi
read -r -s -p "DATA_GO_KR_KEY 붙여넣기(화면에 안 보임): " KEY; echo
[[ -n "$KEY" ]] || { echo "❌ 빈 값"; exit 1; }
tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT; chmod 600 "$tmp"
python3 -c 'import json,sys; print(json.dumps({"Name":sys.argv[1],"Type":"SecureString","Overwrite":True,"Value":sys.stdin.read().strip()}))' "$P" <<<"$KEY" > "$tmp"
aws ssm put-parameter --cli-input-json "file://$tmp" >/dev/null && echo "✅ 저장됨 ($P, SecureString)"
