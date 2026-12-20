#!/usr/bin/env bash
# P0-I1: 네트워크 — VPC 3 / 서브넷 8 / IGW / 라우트 테이블 4 / Peering 2 / 보안 그룹 6 (docs/SPEC.md 5-1, 5-2)
#   infra/up-network.sh --dry-run   만들 것과 이미 있는 것만 보여 준다(읽기 전용 조회만)
#   infra/up-network.sh             만든다. 다시 실행해도 이미 있으면 건너뛴다
#   infra/up-network.sh --verify    설계 의도(비전이 Peering, Processing 무 NAT 등)를 점검만 한다
#   옵션 --sg-cidr-fallback         피어 보안 그룹 참조가 안 될 때만: sg-rds를 서브넷 CIDR로 연다(⚠ 수집기까지 열림)
# NAT는 시간당 과금이라 infra/up-nat.sh로 분리했다.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)   # 피어 SG 참조에만 쓰고 출력하지 않는다

ensure_vpc() {  # 이름 CIDR 변수명
  local name=$1 cidr=$2 var=$3 id have
  read -r id have <<<"$(q aws ec2 describe-vpcs --filters $(tagf "$name") --query 'Vpcs[0].[VpcId,CidrBlock]')"
  if [[ -n "$id" ]]; then
    [[ "$have" == "$cidr" ]] || { echo "❌ $name 의 CIDR이 $have (기대 $cidr)"; exit 1; }
    say "= VPC $name ($id) 이미 있음"
  elif (( DRY )); then
    say "+ VPC $name $cidr 만들 예정"; id="(new:$name)"
  else
    id=$(aws ec2 create-vpc --cidr-block "$cidr" --tag-specifications "$(tag_spec vpc "$name")" --query Vpc.VpcId --output text)
    aws ec2 wait vpc-available --vpc-ids "$id"; say "+ VPC $name ($id) 생성"
  fi
  if ! is_new "$id" && (( ! DRY )); then       # DNS 확인·DNS 호스트 이름 (여러 번 해도 같다)
    aws ec2 modify-vpc-attribute --vpc-id "$id" --enable-dns-support '{"Value":true}'
    aws ec2 modify-vpc-attribute --vpc-id "$id" --enable-dns-hostnames '{"Value":true}'
  fi
  printf -v "$var" '%s' "$id"; save "$var" "$id"
}

ensure_subnet() {  # 이름 VPC_ID CIDR AZ 변수명
  local name=$1 vpc=$2 cidr=$3 az=$4 var=$5 id
  id=$(subnet_id "$name")
  if [[ -n "$id" ]]; then say "= 서브넷 $name ($id) 이미 있음"
  elif (( DRY )); then say "+ 서브넷 $name $cidr $az 만들 예정"; id="(new:$name)"
  else
    id=$(aws ec2 create-subnet --vpc-id "$vpc" --cidr-block "$cidr" --availability-zone "$az" \
         --tag-specifications "$(tag_spec subnet "$name")" --query Subnet.SubnetId --output text)
    say "+ 서브넷 $name ($id) 생성"
  fi
  printf -v "$var" '%s' "$id"; save "$var" "$id"
}

ensure_igw() {  # 이름 VPC_ID 변수명
  local name=$1 vpc=$2 var=$3 id attached
  id=$(igw_id "$name")
  if [[ -n "$id" ]]; then say "= IGW $name ($id) 이미 있음"
  elif (( DRY )); then say "+ IGW $name 만들고 Service VPC에 붙일 예정"; id="(new:$name)"
  else
    id=$(aws ec2 create-internet-gateway --tag-specifications "$(tag_spec internet-gateway "$name")" \
         --query InternetGateway.InternetGatewayId --output text)
    say "+ IGW $name ($id) 생성"
  fi
  if ! is_new "$id" && ! is_new "$vpc" && (( ! DRY )); then
    attached=$(q aws ec2 describe-internet-gateways --internet-gateway-ids "$id" --query 'InternetGateways[0].Attachments[0].VpcId')
    if [[ -z "$attached" ]]; then aws ec2 attach-internet-gateway --internet-gateway-id "$id" --vpc-id "$vpc"; say "  IGW를 VPC에 연결"; fi
  fi
  printf -v "$var" '%s' "$id"; save "$var" "$id"
}

ensure_rt() {  # 이름 VPC_ID 변수명
  local name=$1 vpc=$2 var=$3 id
  id=$(rt_id "$name")
  if [[ -n "$id" ]]; then say "= 라우트 테이블 $name ($id) 이미 있음"
  elif (( DRY )); then say "+ 라우트 테이블 $name 만들 예정"; id="(new:$name)"
  else
    id=$(aws ec2 create-route-table --vpc-id "$vpc" --tag-specifications "$(tag_spec route-table "$name")" \
         --query RouteTable.RouteTableId --output text)
    say "+ 라우트 테이블 $name ($id) 생성"
  fi
  printf -v "$var" '%s' "$id"; save "$var" "$id"
}

ensure_assoc() {  # RT_ID SUBNET_ID 표시이름
  local rt=$1 sn=$2 label=$3 have=""
  if ! is_new "$rt" && ! is_new "$sn"; then
    have=$(q aws ec2 describe-route-tables --route-table-ids "$rt" --query "RouteTables[0].Associations[?SubnetId=='$sn'].RouteTableAssociationId")
  fi
  if [[ -n "$have" ]]; then say "= 연결 $label 이미 있음"
  elif (( DRY )) || is_new "$rt" || is_new "$sn"; then say "+ 연결 $label 예정"
  else aws ec2 associate-route-table --route-table-id "$rt" --subnet-id "$sn" >/dev/null; say "+ 연결 $label"; fi
}

ensure_route() {  # RT_ID 대상CIDR 옵션(--gateway-id|--vpc-peering-connection-id) 대상ID 표시이름
  local rt=$1 cidr=$2 flag=$3 target=$4 label=$5 have=""
  if ! is_new "$rt"; then
    have=$(q aws ec2 describe-route-tables --route-table-ids "$rt" --query "RouteTables[0].Routes[?DestinationCidrBlock=='$cidr'].DestinationCidrBlock")
  fi
  if [[ -n "$have" ]]; then say "= 경로 $label ($cidr) 이미 있음"
  elif (( DRY )) || is_new "$rt" || is_new "$target"; then say "+ 경로 $label ($cidr) 예정"
  else aws ec2 create-route --route-table-id "$rt" --destination-cidr-block "$cidr" "$flag" "$target" >/dev/null; say "+ 경로 $label ($cidr)"; fi
}

ensure_pcx() {  # 이름 VPC_A VPC_B 변수명
  local name=$1 a=$2 b=$3 var=$4 id status i
  id=$(pcx_id "$name")
  if [[ -n "$id" ]]; then say "= Peering $name ($id) 이미 있음"
  elif (( DRY )); then say "+ Peering $name 만들고 수락할 예정"; id="(new:$name)"
  else
    id=$(aws ec2 create-vpc-peering-connection --vpc-id "$a" --peer-vpc-id "$b" \
         --tag-specifications "$(tag_spec vpc-peering-connection "$name")" --query VpcPeeringConnection.VpcPeeringConnectionId --output text)
    say "+ Peering $name ($id) 요청"
  fi
  if ! is_new "$id" && (( ! DRY )); then
    status=$(q aws ec2 describe-vpc-peering-connections --vpc-peering-connection-ids "$id" --query 'VpcPeeringConnections[0].Status.Code')
    if [[ "$status" == "pending-acceptance" ]]; then aws ec2 accept-vpc-peering-connection --vpc-peering-connection-id "$id" >/dev/null; say "  Peering 수락"; fi
    for i in $(seq 1 30); do
      status=$(q aws ec2 describe-vpc-peering-connections --vpc-peering-connection-ids "$id" --query 'VpcPeeringConnections[0].Status.Code')
      [[ "$status" == "active" ]] && break; sleep 2
    done
    [[ "$status" == "active" ]] || { echo "❌ Peering $name 상태가 active가 아님: $status"; exit 1; }
  fi
  printf -v "$var" '%s' "$id"; save "$var" "$id"
}

ensure_sg() {  # 이름 VPC_ID 설명(ASCII) 변수명
  local name=$1 vpc=$2 desc=$3 var=$4 id=""
  if ! is_new "$vpc"; then id=$(sg_id "$name"); fi
  if [[ -n "$id" ]]; then say "= 보안 그룹 $name ($id) 이미 있음"
  elif (( DRY )); then say "+ 보안 그룹 $name 만들 예정"; id="(new:$name)"
  else
    id=$(aws ec2 create-security-group --group-name "$name" --description "$desc" --vpc-id "$vpc" \
         --tag-specifications "$(tag_spec security-group "$name")" --query GroupId --output text)
    say "+ 보안 그룹 $name ($id) 생성"
  fi
  printf -v "$var" '%s' "$id"; save "$var" "$id"
}

authorize() {  # 설명 aws authorize-security-group-ingress 인자들 — 이미 있는 규칙(Duplicate)만 무시
  local label=$1 out; shift
  if (( DRY )); then say "  + 규칙 $label 예정"; return 0; fi
  if out=$(aws ec2 authorize-security-group-ingress "$@" 2>&1); then say "  + 규칙 $label"
  elif [[ "$out" == *InvalidPermission.Duplicate* ]]; then say "  = 규칙 $label 이미 있음"
  else echo "$out" >&2; exit 1; fi
}

verify() {
  local bad=0 f
  ok() { echo "  ✅ $1"; }
  ng() { echo "  ❌ $1"; bad=1; }
  echo "== 설계 점검"
  for pair in svc:10.10.0.0/16 proc:10.20.0.0/16 data:10.30.0.0/16; do
    local id; id=$(vpc_id "specbox-${pair%%:*}-vpc")
    [[ -n "$id" ]] && ok "VPC specbox-${pair%%:*}-vpc ${pair#*:}" || ng "VPC specbox-${pair%%:*}-vpc 없음"
  done
  local n; n=$(q aws ec2 describe-subnets --filters "Name=tag:Project,Values=specbox" --query 'length(Subnets)')
  [[ "$n" == "8" ]] && ok "서브넷 8개" || ng "서브넷 ${n:-0}개 (기대 8)"
  for p in specbox-pcx-svc-data specbox-pcx-proc-data; do
    local id st=""; id=$(pcx_id "$p")
    [[ -n "$id" ]] && st=$(q aws ec2 describe-vpc-peering-connections --vpc-peering-connection-ids "$id" --query 'VpcPeeringConnections[0].Status.Code')
    [[ "$st" == "active" ]] && ok "Peering $p active" || ng "Peering $p 상태: ${st:-없음}"
  done
  for r in specbox-rt-proc specbox-rt-data; do
    local id c; id=$(rt_id "$r")
    c=$(q aws ec2 describe-route-tables --route-table-ids "${id:-rtb-none}" --query "length(RouteTables[0].Routes[?DestinationCidrBlock=='0.0.0.0/0'])" 2>/dev/null || echo x)
    [[ "$c" == "0" ]] && ok "$r 에 0.0.0.0/0 없음 (인터넷 경로 없음)" || ng "$r 기본 경로 점검 실패 (값: ${c:-없음})"
  done
  # 비전이: Service↔Processing 직접 경로가 어디에도 없어야 한다
  local svc_rt proc_rt c1 c2
  for r in specbox-rt-svc-public specbox-rt-svc-private; do
    c1=$(q aws ec2 describe-route-tables --route-table-ids "$(rt_id $r)" --query "length(RouteTables[0].Routes[?DestinationCidrBlock=='10.20.0.0/16'])" 2>/dev/null || echo x)
    [[ "$c1" == "0" ]] && ok "$r 에 Processing(10.20/16) 경로 없음" || ng "$r 에 Processing 경로가 있거나 점검 실패 ($c1)"
  done
  c2=$(q aws ec2 describe-route-tables --route-table-ids "$(rt_id specbox-rt-proc)" --query "length(RouteTables[0].Routes[?DestinationCidrBlock=='10.10.0.0/16'])" 2>/dev/null || echo x)
  [[ "$c2" == "0" ]] && ok "specbox-rt-proc 에 Service(10.10/16) 경로 없음" || ng "specbox-rt-proc 에 Service 경로가 있거나 점검 실패 ($c2)"
  # sg-rds: web·worker만 허용, collector는 없다
  local rds web wk col src
  rds=$(sg_id specbox-sg-rds); web=$(sg_id specbox-sg-web); wk=$(sg_id specbox-sg-worker); col=$(sg_id specbox-sg-collector)
  src=$(q aws ec2 describe-security-groups --group-ids "${rds:-sg-none}" --query 'SecurityGroups[0].IpPermissions[].UserIdGroupPairs[].GroupId' 2>/dev/null || true)
  if [[ -n "$rds" && "$src" == *"$web"* && "$src" == *"$wk"* ]]; then ok "sg-rds 3306 허용: sg-web, sg-worker"; else ng "sg-rds에 sg-web·sg-worker 참조가 없음 (--sg-cidr-fallback을 썼다면 CIDR 규칙)"; fi
  if [[ -n "$col" && "$src" != *"$col"* ]]; then ok "sg-rds에 sg-collector 없음"; else ng "sg-rds에 sg-collector가 있거나 sg-collector 없음"; fi
  for g in specbox-sg-collector specbox-sg-worker; do
    local id c; id=$(sg_id $g)
    c=$(q aws ec2 describe-security-groups --group-ids "${id:-sg-none}" --query 'length(SecurityGroups[0].IpPermissions)' 2>/dev/null || echo x)
    [[ "$c" == "0" ]] && ok "$g 인바운드 규칙 없음" || ng "$g 인바운드 규칙 점검 실패 ($c)"
  done
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}

if (( VERIFY_ONLY )); then verify; exit $?; fi

(( DRY )) && echo "== DRY-RUN: 읽기 전용 조회만 합니다. 아무것도 만들지 않습니다." || echo "== 네트워크 생성 (리전 $AWS_DEFAULT_REGION, 프로필 $AWS_PROFILE)"

echo "[1/7] VPC"
ensure_vpc specbox-svc-vpc  10.10.0.0/16 VPC_SVC
ensure_vpc specbox-proc-vpc 10.20.0.0/16 VPC_PROC
ensure_vpc specbox-data-vpc 10.30.0.0/16 VPC_DATA

echo "[2/7] 서브넷"
ensure_subnet specbox-svc-public-a   "$VPC_SVC"  10.10.1.0/24  us-east-1a SUBNET_SVC_PUBLIC_A
ensure_subnet specbox-svc-public-b   "$VPC_SVC"  10.10.2.0/24  us-east-1b SUBNET_SVC_PUBLIC_B
ensure_subnet specbox-svc-private-a  "$VPC_SVC"  10.10.11.0/24 us-east-1a SUBNET_SVC_PRIVATE_A
ensure_subnet specbox-svc-private-b  "$VPC_SVC"  10.10.12.0/24 us-east-1b SUBNET_SVC_PRIVATE_B
ensure_subnet specbox-proc-private-a "$VPC_PROC" 10.20.11.0/24 us-east-1a SUBNET_PROC_PRIVATE_A
ensure_subnet specbox-proc-private-b "$VPC_PROC" 10.20.12.0/24 us-east-1b SUBNET_PROC_PRIVATE_B
ensure_subnet specbox-data-db-a      "$VPC_DATA" 10.30.21.0/24 us-east-1a SUBNET_DATA_DB_A
ensure_subnet specbox-data-db-b      "$VPC_DATA" 10.30.22.0/24 us-east-1b SUBNET_DATA_DB_B

echo "[3/7] 인터넷 게이트웨이 (Service VPC만)"
ensure_igw specbox-igw "$VPC_SVC" IGW_ID

echo "[4/7] 라우트 테이블과 서브넷 연결"
ensure_rt specbox-rt-svc-public  "$VPC_SVC"  RT_SVC_PUBLIC
ensure_rt specbox-rt-svc-private "$VPC_SVC"  RT_SVC_PRIVATE
ensure_rt specbox-rt-proc        "$VPC_PROC" RT_PROC
ensure_rt specbox-rt-data        "$VPC_DATA" RT_DATA
ensure_assoc "$RT_SVC_PUBLIC"  "$SUBNET_SVC_PUBLIC_A"   "rt-svc-public → svc-public-a"
ensure_assoc "$RT_SVC_PUBLIC"  "$SUBNET_SVC_PUBLIC_B"   "rt-svc-public → svc-public-b"
ensure_assoc "$RT_SVC_PRIVATE" "$SUBNET_SVC_PRIVATE_A"  "rt-svc-private → svc-private-a"
ensure_assoc "$RT_SVC_PRIVATE" "$SUBNET_SVC_PRIVATE_B"  "rt-svc-private → svc-private-b"
ensure_assoc "$RT_PROC"        "$SUBNET_PROC_PRIVATE_A" "rt-proc → proc-private-a"
ensure_assoc "$RT_PROC"        "$SUBNET_PROC_PRIVATE_B" "rt-proc → proc-private-b"
ensure_assoc "$RT_DATA"        "$SUBNET_DATA_DB_A"      "rt-data → data-db-a"
ensure_assoc "$RT_DATA"        "$SUBNET_DATA_DB_B"      "rt-data → data-db-b"

echo "[5/7] VPC Peering 2개 (Service–Data, Processing–Data. 전이되지 않으므로 Service↔Processing 경로는 없다)"
ensure_pcx specbox-pcx-svc-data  "$VPC_SVC"  "$VPC_DATA" PCX_SVC_DATA
ensure_pcx specbox-pcx-proc-data "$VPC_PROC" "$VPC_DATA" PCX_PROC_DATA

echo "[6/7] 경로 (rt-proc·rt-data에는 0.0.0.0/0을 넣지 않는다. rt-svc-private의 NAT 경로는 up-nat.sh)"
ensure_route "$RT_SVC_PUBLIC"  0.0.0.0/0    --gateway-id                 "$IGW_ID"        "rt-svc-public → IGW"
ensure_route "$RT_SVC_PRIVATE" 10.30.0.0/16 --vpc-peering-connection-id  "$PCX_SVC_DATA"  "rt-svc-private → pcx-svc-data"
ensure_route "$RT_PROC"        10.30.0.0/16 --vpc-peering-connection-id  "$PCX_PROC_DATA" "rt-proc → pcx-proc-data"
ensure_route "$RT_DATA"        10.10.0.0/16 --vpc-peering-connection-id  "$PCX_SVC_DATA"  "rt-data → pcx-svc-data"
ensure_route "$RT_DATA"        10.20.0.0/16 --vpc-peering-connection-id  "$PCX_PROC_DATA" "rt-data → pcx-proc-data"

echo "[7/7] 보안 그룹 6개"
ensure_sg specbox-sg-alb       "$VPC_SVC"  "ALB: HTTP from internet"          SG_ALB
ensure_sg specbox-sg-web       "$VPC_SVC"  "Web: 8000 from ALB only"          SG_WEB
ensure_sg specbox-sg-collector "$VPC_SVC"  "Collector: no inbound"            SG_COLLECTOR
ensure_sg specbox-sg-worker    "$VPC_PROC" "Worker: no inbound"               SG_WORKER
ensure_sg specbox-sg-endpoint  "$VPC_PROC" "Interface endpoints: 443 from VPC" SG_ENDPOINT
ensure_sg specbox-sg-rds       "$VPC_DATA" "RDS: 3306 from web and worker"    SG_RDS
authorize "sg-alb 80 ← 0.0.0.0/0"      --group-id "$SG_ALB"      --protocol tcp --port 80   --cidr 0.0.0.0/0
authorize "sg-web 8000 ← sg-alb"       --group-id "$SG_WEB"      --protocol tcp --port 8000 --source-group "$SG_ALB"
authorize "sg-endpoint 443 ← 10.20/16" --group-id "$SG_ENDPOINT" --protocol tcp --port 443  --cidr 10.20.0.0/16
if (( SG_CIDR_FALLBACK )); then
  echo "  ⚠ --sg-cidr-fallback: sg-rds를 서브넷 CIDR로 엽니다. 같은 서브넷의 수집기도 DB에 닿을 수 있어 설계(수집기 DB 차단)가 약해집니다. 보고서에 기록하세요."
  for cidr in 10.10.11.0/24 10.10.12.0/24 10.20.11.0/24 10.20.12.0/24; do
    authorize "sg-rds 3306 ← $cidr" --group-id "$SG_RDS" --protocol tcp --port 3306 --cidr "$cidr"
  done
else
  authorize "sg-rds 3306 ← sg-web (Peering 경유)" --group-id "$SG_RDS" --ip-permissions \
    "IpProtocol=tcp,FromPort=3306,ToPort=3306,UserIdGroupPairs=[{GroupId=$SG_WEB,UserId=$ACCOUNT,VpcPeeringConnectionId=$PCX_SVC_DATA}]"
  authorize "sg-rds 3306 ← sg-worker (Peering 경유)" --group-id "$SG_RDS" --ip-permissions \
    "IpProtocol=tcp,FromPort=3306,ToPort=3306,UserIdGroupPairs=[{GroupId=$SG_WORKER,UserId=$ACCOUNT,VpcPeeringConnectionId=$PCX_PROC_DATA}]"
fi

if (( DRY )); then echo "== DRY-RUN 끝. 실제로 만들려면 --dry-run 없이 실행하세요."; else echo; verify; fi
