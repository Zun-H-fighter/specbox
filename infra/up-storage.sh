#!/usr/bin/env bash
# P0-I2: 저장소·큐 — S3 버킷 3(퍼블릭 차단, SSE-S3) / S3 Gateway Endpoint 2 / 원본 버킷 정책(SPEC 5-4)
#        / SQS specbox-jobs(가시성 300초) + DLQ(최대 수신 3) / SQS Interface Endpoint(Processing)
#   infra/up-storage.sh --dry-run | (실행) | --verify
# ⚠ SQS Interface Endpoint는 시간당 과금 → 안 쓸 때 infra/down-endpoints.sh
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"

REGION=us-east-1
# state.env를 읽어 network 단계에서 만든 ID를 쓴다
[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
for v in VPC_SVC VPC_PROC RT_SVC_PRIVATE RT_PROC SUBNET_PROC_PRIVATE_A SUBNET_PROC_PRIVATE_B SG_ENDPOINT; do
  [[ -n "${!v:-}" ]] || { echo "❌ $v 없음 — 먼저 infra/up-network.sh 를 실행하세요"; exit 1; }
done

# 버킷 이름 접미사: 무작위 8자리를 한 번만 만들어 기억한다(계정 번호는 쓰지 않는다)
if [[ -z "${BUCKET_SUFFIX:-}" ]]; then
  BUCKET_SUFFIX=$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n' | head -c 8)
  save BUCKET_SUFFIX "$BUCKET_SUFFIX"
fi
B_ORIG="specbox-originals-$BUCKET_SUFFIX"; B_POST="specbox-postings-$BUCKET_SUFFIX"; B_LOGS="specbox-logs-$BUCKET_SUFFIX"

bucket_exists() { aws s3api head-bucket --bucket "$1" >/dev/null 2>&1; }

ensure_bucket() {  # 버킷 이름
  local b=$1
  if bucket_exists "$b"; then say "= 버킷 $b 이미 있음"
  elif (( DRY )); then say "+ 버킷 $b 만들 예정"; return 0
  else aws s3api create-bucket --bucket "$b" >/dev/null; say "+ 버킷 $b 생성"; fi
  (( DRY )) && return 0
  aws s3api put-public-access-block --bucket "$b" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  # 원본 서류 버킷만 SSE-KMS(AWS 관리형 키 aws/s3, P1-I13에서 랩 동작 확인). 나머지는 SSE-S3.
  if [[ "$b" == "$B_ORIG" ]]; then
    aws s3api put-bucket-encryption --bucket "$b" --server-side-encryption-configuration \
      '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"aws:kms"},"BucketKeyEnabled":true}]}'
  else
    aws s3api put-bucket-encryption --bucket "$b" --server-side-encryption-configuration \
      '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
  fi
}

vpce_id() { q aws ec2 describe-vpc-endpoints --filters "Name=tag:Name,Values=$1" "Name=vpc-endpoint-state,Values=pending,available" --query 'VpcEndpoints[0].VpcEndpointId'; }

ensure_s3_gw() {  # 이름 VPC RT 변수명
  local name=$1 vpc=$2 rt=$3 var=$4 id rts
  id=$(vpce_id "$name")
  if [[ -n "$id" ]]; then
    say "= S3 Gateway Endpoint $name ($id) 이미 있음"
    rts=$(q aws ec2 describe-vpc-endpoints --vpc-endpoint-ids "$id" --query 'VpcEndpoints[0].RouteTableIds')
    if [[ "$rts" != *"$rt"* ]] && (( ! DRY )); then aws ec2 modify-vpc-endpoint --vpc-endpoint-id "$id" --add-route-table-ids "$rt" >/dev/null; say "  라우트 테이블 연결 추가"; fi
  elif (( DRY )); then say "+ S3 Gateway Endpoint $name 만들 예정 (라우트 테이블 $rt)"; id="(new:$name)"
  else
    id=$(aws ec2 create-vpc-endpoint --vpc-id "$vpc" --service-name "com.amazonaws.$REGION.s3" --vpc-endpoint-type Gateway \
         --route-table-ids "$rt" --tag-specifications "$(tag_spec vpc-endpoint "$name")" --query VpcEndpoint.VpcEndpointId --output text)
    say "+ S3 Gateway Endpoint $name ($id) 생성"
  fi
  printf -v "$var" '%s' "$id"; save "$var" "$id"
}

queue_url() { aws sqs get-queue-url --queue-name "$1" --query QueueUrl --output text 2>/dev/null || true; }

ensure_queue() {  # 이름 변수명 속성JSON
  local name=$1 var=$2 attrs=$3 url
  url=$(queue_url "$name")
  if [[ -n "$url" ]]; then say "= 큐 $name 이미 있음"
  elif (( DRY )); then say "+ 큐 $name 만들 예정"; url="(new:$name)"
  else url=$(aws sqs create-queue --queue-name "$name" --tags Project=specbox --query QueueUrl --output text); say "+ 큐 $name 생성"; fi
  if ! is_new "$url" && (( ! DRY )); then aws sqs set-queue-attributes --queue-url "$url" --attributes "$attrs"; fi   # 속성은 매번 같은 값으로 맞춘다
  printf -v "$var" '%s' "$url"; save "$var" "$url"
}

verify() {
  local bad=0
  ok() { echo "  ✅ $1"; }; ng() { echo "  ❌ $1"; bad=1; }
  echo "== 설계 점검"
  local b
  for b in "$B_ORIG" "$B_POST" "$B_LOGS"; do
    if ! bucket_exists "$b"; then ng "버킷 $b 없음"; continue; fi
    local pab enc want label
    pab=$(q aws s3api get-public-access-block --bucket "$b" --query 'PublicAccessBlockConfiguration.[BlockPublicAcls,IgnorePublicAcls,BlockPublicPolicy,RestrictPublicBuckets]')
    enc=$(q aws s3api get-bucket-encryption --bucket "$b" --query 'ServerSideEncryptionConfiguration.Rules[0].ApplyServerSideEncryptionByDefault.SSEAlgorithm')
    want=AES256; label="SSE-S3"; [[ "$b" == "$B_ORIG" ]] && { want=aws:kms; label="SSE-KMS(aws/s3)"; }
    [[ "$pab" == "True	True	True	True" && "$enc" == "$want" ]] && ok "버킷 ${b%-*}-… 퍼블릭 차단 4종 + $label" || ng "버킷 ${b%-*}-… 퍼블릭 차단/암호화 점검 실패 ($pab / $enc)"
  done
  local svc proc pol
  svc=$(vpce_id specbox-vpce-s3-svc); proc=$(vpce_id specbox-vpce-s3-proc)
  [[ -n "$svc" && -n "$proc" ]] && ok "S3 Gateway Endpoint 2개 (service·processing)" || ng "S3 Gateway Endpoint 부족"
  pol=$(q aws s3api get-bucket-policy --bucket "$B_ORIG" --query Policy)
  if [[ "$pol" == *"$proc"* && "$pol" == *"$svc"* && "$pol" == *DenyReadExceptProcessing* && "$pol" == *DenyWriteExceptService* ]]; then
    ok "원본 버킷 정책: 읽기=Processing vpce, 쓰기=Service vpce 외 거부"; else ng "원본 버킷 정책 점검 실패"; fi
  # 실제로 막히는지: 이 컴퓨터(VPC 밖)에서 원본 버킷에 쓰기 → AccessDenied여야 한다
  local out; out=$(echo "specbox-verify" | aws s3 cp - "s3://$B_ORIG/_verify_should_fail.txt" 2>&1 || true)
  [[ "$out" == *AccessDenied* ]] && ok "VPC 밖에서 원본 버킷 PUT → AccessDenied (의도된 차단)" || ng "VPC 밖 PUT이 막히지 않음: ${out:0:80}"
  # 공고 버킷은 정상 동작
  if echo x | aws s3 cp - "s3://$B_POST/_verify.txt" >/dev/null 2>&1 && aws s3 rm "s3://$B_POST/_verify.txt" >/dev/null 2>&1; then ok "공고 버킷 쓰기·삭제 정상"; else ng "공고 버킷 쓰기 실패"; fi
  local jurl durl vt rp
  jurl=$(queue_url specbox-jobs); durl=$(queue_url specbox-jobs-dlq)
  if [[ -n "$jurl" && -n "$durl" ]]; then
    vt=$(q aws sqs get-queue-attributes --queue-url "$jurl" --attribute-names VisibilityTimeout --query Attributes.VisibilityTimeout)
    rp=$(q aws sqs get-queue-attributes --queue-url "$jurl" --attribute-names RedrivePolicy --query Attributes.RedrivePolicy)
    [[ "$vt" == "300" && "$rp" == *'"maxReceiveCount":3'* || "$rp" == *'"maxReceiveCount": 3'* || "$rp" == *'"maxReceiveCount":"3"'* ]] && [[ "$vt" == "300" ]] \
      && ok "SQS specbox-jobs: 가시성 300초, DLQ 최대 수신 3" || ng "SQS 속성 점검 실패 (가시성 $vt, $rp)"
  else ng "SQS 큐 없음"; fi
  local qe st
  qe=$(vpce_id specbox-vpce-sqs-proc)
  [[ -n "$qe" ]] && st=$(q aws ec2 describe-vpc-endpoints --vpc-endpoint-ids "$qe" --query 'VpcEndpoints[0].State')
  [[ "${st:-}" == "available" ]] && ok "SQS Interface Endpoint (Processing) available" || ng "SQS Interface Endpoint 상태: ${st:-없음}"
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}

if (( VERIFY_ONLY )); then verify; exit $?; fi
(( DRY )) && echo "== DRY-RUN: 읽기 전용 조회만 합니다." || echo "== 저장소·큐 생성 (리전 $REGION)"

echo "[1/5] S3 버킷 3개 (퍼블릭 차단, SSE-S3)"
ensure_bucket "$B_ORIG"; ensure_bucket "$B_POST"; ensure_bucket "$B_LOGS"

echo "[2/5] S3 Gateway Endpoint 2개"
ensure_s3_gw specbox-vpce-s3-svc  "$VPC_SVC"  "$RT_SVC_PRIVATE" VPCE_S3_SVC
ensure_s3_gw specbox-vpce-s3-proc "$VPC_PROC" "$RT_PROC"        VPCE_S3_PROC

echo "[3/5] 원본 버킷 정책 (읽기=Processing 엔드포인트만, 쓰기=Service 엔드포인트만)"
if is_new "$VPCE_S3_SVC" || is_new "$VPCE_S3_PROC" || ! bucket_exists "$B_ORIG"; then
  say "+ 엔드포인트·버킷이 만들어진 뒤 적용 예정 (정책이 먼저 걸려 잠기는 일을 막기 위해 순서 고정)"
else
  policy=$(sed -e "s/__BUCKET__/$B_ORIG/g" -e "s/__PROC_VPCE__/$VPCE_S3_PROC/" -e "s/__SVC_VPCE__/$VPCE_S3_SVC/" "$INFRA_DIR/policies/originals-bucket.json.tmpl")
  if (( DRY )); then say "+ 정책 적용 예정"; else aws s3api put-bucket-policy --bucket "$B_ORIG" --policy "$policy"; say "= 정책을 같은 내용으로 맞춤 (콘솔·CLI에서도 원본을 열 수 없음: 의도된 동작)"; fi
fi

echo "[4/5] SQS 큐 + DLQ"
ensure_queue specbox-jobs-dlq QUEUE_DLQ_URL '{"MessageRetentionPeriod":"1209600","SqsManagedSseEnabled":"true"}'
if is_new "$QUEUE_DLQ_URL"; then dlq_arn="(new)"; else dlq_arn=$(aws sqs get-queue-attributes --queue-url "$QUEUE_DLQ_URL" --attribute-names QueueArn --query Attributes.QueueArn --output text); fi
redrive=$(printf '{"deadLetterTargetArn":"%s","maxReceiveCount":"3"}' "$dlq_arn")
attrs=$(python3 -c 'import json,sys; print(json.dumps({"VisibilityTimeout":"300","SqsManagedSseEnabled":"true","RedrivePolicy":sys.argv[1]}))' "$redrive")
ensure_queue specbox-jobs QUEUE_URL "$attrs"

echo "[5/5] SQS Interface Endpoint (Processing, 시간당 과금)"
qe=$(vpce_id specbox-vpce-sqs-proc)
if [[ -n "$qe" ]]; then say "= SQS Interface Endpoint ($qe) 이미 있음"
elif (( DRY )); then say "+ SQS Interface Endpoint 만들 예정 (proc-private-a,b / sg-endpoint / Private DNS)"; qe="(new:sqs)"
else
  qe=$(aws ec2 create-vpc-endpoint --vpc-id "$VPC_PROC" --service-name "com.amazonaws.$REGION.sqs" --vpc-endpoint-type Interface \
       --subnet-ids "$SUBNET_PROC_PRIVATE_A" "$SUBNET_PROC_PRIVATE_B" --security-group-ids "$SG_ENDPOINT" --private-dns-enabled \
       --tag-specifications "$(tag_spec vpc-endpoint specbox-vpce-sqs-proc)" --query VpcEndpoint.VpcEndpointId --output text)
  say "+ SQS Interface Endpoint ($qe) 생성, available 대기 중…"
  for i in $(seq 1 60); do
    st=$(q aws ec2 describe-vpc-endpoints --vpc-endpoint-ids "$qe" --query 'VpcEndpoints[0].State'); [[ "$st" == "available" ]] && break; sleep 5
  done
  [[ "$st" == "available" ]] || { echo "❌ SQS Interface Endpoint 상태: $st → SPEC 5-6 대체안(Processing에 NAT 추가, 보고서에 기록)을 검토하세요"; exit 1; }
fi
save VPCE_SQS_PROC "$qe"

if (( DRY )); then echo "== DRY-RUN 끝"; else echo; verify; fi
