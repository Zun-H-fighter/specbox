#!/usr/bin/env bash
# P0-I8: 침해 가정 테스트 5개(SPEC 5-5). 결과는 docs/evidence/logs/verify.txt 에도 저장된다.
#   infra/verify.sh
# 선행: Web·수집기·Worker 구성이 떠 있을 것. Worker에는 명령을 보낼 수 없어서(Processing에 ec2messages/ssmmessages 없음)
# 3·5번은 '같은 서브넷·SG·프로파일의 프로브 임시 인스턴스'에서 시험하고 결과를 S3로 받는다(Worker 자체가 아님을 로그에 밝힌다).
# 시험 중에만 sg-worker에 ICMP(10.10.0.0/16)를 열고, 끝나면(실패해도) 닫는다. 프로브·시험 객체도 지운다.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
for v in SG_WORKER SUBNET_PROC_PRIVATE_A BUCKET_SUFFIX QUEUE_URL; do [[ -n "${!v:-}" ]] || { echo "❌ $v 없음"; exit 1; }; done
LOG="$INFRA_DIR/../docs/evidence/logs/verify.txt"; mkdir -p "$(dirname "$LOG")"
exec > >(sed -u 's/[0-9]\{12\}/<account>/g' | tee "$LOG") 2>&1     # 계정 번호(12자리)는 화면·증거 로그에 남기지 않는다
B_ORIG="specbox-originals-$BUCKET_SUFFIX"; B_POST="specbox-postings-$BUCKET_SUFFIX"
RDS_HOST=$(aws ssm get-parameter --name /specbox/db_host --query Parameter.Value --output text)
run() { bash "$INFRA_DIR/run-on.sh" "$@" 2>&1 || true; }
PASS=0; FAIL=0
check() { if [[ "$1" == "ok" ]]; then echo "  ✅ PASS  $2"; PASS=$((PASS+1)); else echo "  ❌ FAIL  $2"; FAIL=$((FAIL+1)); fi; }
probe=""; icmp_open=0
cleanup() {
  (( icmp_open )) && aws ec2 revoke-security-group-ingress --group-id "$SG_WORKER" --protocol icmp --port -1 --cidr 10.10.0.0/16 >/dev/null 2>&1 && echo "[정리] sg-worker ICMP 규칙 닫음"
  [[ -n "$probe" ]] && aws ec2 terminate-instances --instance-ids "$probe" >/dev/null 2>&1 && echo "[정리] 프로브 인스턴스 종료"
  run specbox-web "aws s3 rm s3://$B_ORIG/_verify/web-upload.txt >/dev/null 2>&1; aws s3 rm s3://$B_ORIG/_verify/probe-put.txt >/dev/null 2>&1; echo cleaned" >/dev/null
  aws s3 rm "s3://$B_POST/verify/probe.txt" >/dev/null 2>&1 || true
}
trap cleanup EXIT
echo "== 침해 가정 테스트 $(date '+%Y-%m-%d %H:%M:%S')  (리전 $AWS_DEFAULT_REGION)"

echo; echo "[1] 웹 서버가 털려 원본을 빼내려 함 — Web 인스턴스: 업로드 성공, 읽기 AccessDenied"
out=$(run specbox-web "echo specbox-verify | aws s3 cp - s3://$B_ORIG/_verify/web-upload.txt 2>&1 && echo PUT_OK; aws s3api get-object --bucket $B_ORIG --key _verify/web-upload.txt /tmp/_denied.txt 2>&1 | head -c 300; rm -f /tmp/_denied.txt")
echo "$out" | sed 's/^/     /'
[[ "$out" == *PUT_OK* && "$out" == *AccessDenied* ]] && check ok "업로드(PUT)는 성공, 같은 객체 읽기(GET)는 AccessDenied" || check no "테스트 1"

echo; echo "[2] 수집기가 털려 DB에 접근하려 함 — 같은 RDS:3306 접속을 Web(대조군)과 수집기에서"
probe_cmd="timeout 5 bash -c '</dev/tcp/$RDS_HOST/3306' 2>/dev/null; echo rc=\$?"
w=$(run specbox-web "$probe_cmd"); c=$(run specbox-collector "$probe_cmd")
echo "     web(대조군)   : $w"; echo "     collector     : $c"
[[ "$w" == *"rc=0"* && "$c" == *"rc=124"* ]] && check ok "Web은 열림(rc=0), 수집기는 타임아웃(rc=124) — sg-rds가 sg-collector를 허용하지 않음" || check no "테스트 2 (web=$w collector=$c)"

echo; echo "[3]·[5] 처리 서버(Worker와 같은 서브넷·SG·프로파일의 프로브): 외부 유출 실패, 원본 읽기·SQS는 성공"
ud=$(mktemp); trap 'rm -f "$ud"; cleanup' EXIT
python3 - "$INFRA_DIR/user-data-probe.sh.tmpl" "$B_ORIG" "$QUEUE_URL" "$B_POST" > "$ud" <<'PY'
import sys
t = open(sys.argv[1], encoding="utf-8").read()
for k, v in zip(("__ORIGINALS__", "__QUEUE_URL__", "__POSTINGS__"), sys.argv[2:]):
    t = t.replace(k, v)
assert "__" not in t, "치환되지 않은 자리표시자"
print(t, end="")
PY
base=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Value --output text)
probe=$(aws ec2 run-instances --image-id "$base" --instance-type t3.micro --subnet-id "$SUBNET_PROC_PRIVATE_A" --security-group-ids "$SG_WORKER" \
        --iam-instance-profile Name=LabInstanceProfile --metadata-options HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=2 \
        --instance-initiated-shutdown-behavior terminate --user-data "file://$ud" --tag-specifications "$(tag_spec instance specbox-probe)" \
        --query 'Instances[0].InstanceId' --output text)
echo "     프로브 $probe 시작 (Processing 서브넷, sg-worker). 결과 대기(최대 5분)…"
res=""; for i in $(seq 1 30); do sleep 10; res=$(aws s3 cp "s3://$B_POST/verify/probe.txt" - 2>/dev/null || true); [[ -n "$res" ]] && break; done
echo "$res" | sed 's/^/     /'
cu=$(grep '^curl_example=' <<<"$res" || true)
[[ -n "$res" && "$cu" != *"=200"* && "$cu" == *"exit="[1-9]* ]] && check ok "[3] 프로브에서 https://example.com 실패 (인터넷 경로 없음)" || check no "[3] 외부 접속 결과 이상: $cu"
wc=$(run specbox-web "curl -s -m 5 -o /dev/null -w '%{http_code}' https://example.com; echo ' (Web 대조군 exit='\$?')'")
echo "     web(대조군) curl: $wc"
g=$(grep '^s3_get_originals=' <<<"$res" || true); p=$(grep '^s3_put_originals=' <<<"$res" || true); s=$(grep '^sqs_attributes=' <<<"$res" || true)
[[ "$g" == *specbox-verify* ]] && check ok "[5] 프로브(Processing)에서 원본 GET 성공 — Web이 올린 객체를 읽음" || check no "[5] 원본 GET 실패: $g"
[[ "$p" == *AccessDenied* ]] && check ok "[5+] 프로브에서 원본 PUT은 AccessDenied (Processing은 읽기 전용)" || check no "[5+] 원본 PUT이 막히지 않음: $p"
[[ "$s" == *arn:aws:sqs:* ]] && check ok "[5] 프로브에서 SQS 호출 성공 (NAT 없이 SQS Interface Endpoint)" || check no "[5] SQS 호출 실패: $s"

echo; echo "[4] 웹에서 처리 서버로 이동하려 함 — 경로 부재 확인(시험 동안만 sg-worker에 ICMP 허용)"
pip=$(aws ec2 describe-instances --instance-ids "$probe" --query 'Reservations[0].Instances[0].PrivateIpAddress' --output text)
aws ec2 authorize-security-group-ingress --group-id "$SG_WORKER" --protocol icmp --port -1 --cidr 10.10.0.0/16 >/dev/null && icmp_open=1
echo "     sg-worker에 ICMP(10.10.0.0/16) 임시 허용 → 보안 그룹은 통과시키는 상태에서 시험"
pg=$(run specbox-web "command -v ping >/dev/null || dnf install -y iputils >/dev/null 2>&1; ping -c 3 -W 2 $pip 2>&1 | tail -3")
echo "$pg" | sed 's/^/     /'
rt=$(q aws ec2 describe-route-tables --route-table-ids "$RT_SVC_PRIVATE" --query "length(RouteTables[0].Routes[?DestinationCidrBlock=='10.20.0.0/16'])")
[[ "$pg" == *"100% packet loss"* && "$rt" == "0" ]] && check ok "[4] 보안 그룹이 열려 있어도 Web→Worker ping 100% 손실 — Service 라우트에 10.20.0.0/16 없음(경로 부재)" || check no "[4] 결과 이상 (route=$rt)"

echo; echo "== 결과: PASS $PASS / FAIL $FAIL"
trap - EXIT; rm -f "$ud"; cleanup
chk=$(q aws ec2 describe-security-groups --group-ids "$SG_WORKER" --query 'length(SecurityGroups[0].IpPermissions)')
[[ "$chk" == "0" ]] && echo "✅ sg-worker 인바운드 규칙 0개로 복구됨" || { echo "❌ sg-worker 인바운드 규칙이 남아 있음($chk) — 수동 확인 필요"; FAIL=$((FAIL+1)); }
(( FAIL == 0 )) && echo "✅ 모든 침해 가정 테스트 통과" || { echo "❌ 실패 항목 있음"; exit 1; }
