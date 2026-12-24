#!/usr/bin/env bash
# P0-I3: RDS MySQL 8.0 db.t3.micro 단일 AZ — Data VPC 서브넷 그룹(a·b), sg-rds, 비공개. 비밀번호는 SSM SecureString.
#   infra/up-rds.sh --dry-run | (실행) | --verify
# 멈춰 있으면 시작하고, 이미 있으면 건너뛴다. 끝내려면 infra/down-rds.sh(중지). ⚠ 시간당 과금.
# 스키마 적용은 여기서 하지 않는다: RDS는 비공개라 이 컴퓨터에서 닿지 않는다 → Web/Worker 인스턴스에서 `python -m scripts.apply_schema`.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
parse_flags "$@"

[[ -f "$STATE_FILE" ]] && { set -a; source "$STATE_FILE"; set +a; }
for v in SG_RDS SUBNET_DATA_DB_A SUBNET_DATA_DB_B; do
  [[ -n "${!v:-}" ]] || { echo "❌ $v 없음 — 먼저 infra/up-network.sh 를 실행하세요"; exit 1; }
done
DBID=specbox-db; SUBNET_GROUP=specbox-db-subnets; DB_USER=specbox; DB_NAME=specbox
PW_PARAM=/specbox/db_password; HOST_PARAM=/specbox/db_host

db_field() { q aws rds describe-db-instances --db-instance-identifier "$DBID" --query "DBInstances[0].$1" 2>/dev/null || true; }
param_type() { aws ssm get-parameter --name "$1" --query Parameter.Type --output text 2>/dev/null || true; }   # 값은 읽지 않는다

wait_available() {
  local i st
  for i in $(seq 1 90); do st=$(db_field DBInstanceStatus); [[ "$st" == "available" ]] && return 0; sleep 10; done
  echo "❌ RDS 상태가 available이 되지 않음: $st"; return 1
}

verify() {
  local bad=0; ok() { echo "  ✅ $1"; }; ng() { echo "  ❌ $1"; bad=1; }
  echo "== 설계 점검"
  [[ "$(db_field DBInstanceStatus)" == "available" ]] && ok "RDS $DBID available" || ng "RDS 상태: $(db_field DBInstanceStatus)"
  [[ "$(db_field DBInstanceClass)" == "db.t3.micro" && "$(db_field Engine)" == "mysql" && "$(db_field EngineVersion)" == 8.0.* ]] && ok "mysql 8.0 / db.t3.micro" || ng "엔진·클래스 불일치"
  [[ "$(db_field MultiAZ)" == "False" ]] && ok "단일 AZ (랩 제약)" || ng "MultiAZ 값 이상"
  [[ "$(db_field PubliclyAccessible)" == "False" ]] && ok "퍼블릭 접근 불가" || ng "퍼블릭 접근 가능 상태"
  [[ "$(db_field 'VpcSecurityGroups[0].VpcSecurityGroupId')" == "$SG_RDS" ]] && ok "보안 그룹 = sg-rds" || ng "보안 그룹 불일치"
  [[ "$(db_field 'DBSubnetGroup.VpcId')" == "$VPC_DATA" ]] && ok "Data VPC에 있음" || ng "VPC 불일치"
  [[ "$(param_type $PW_PARAM)" == "SecureString" ]] && ok "SSM $PW_PARAM = SecureString" || ng "SSM 비밀번호 파라미터 없음/형식 불일치"
  [[ -n "$(param_type $HOST_PARAM)" ]] && ok "SSM $HOST_PARAM 있음" || ng "SSM 호스트 파라미터 없음"
  (( bad == 0 )) && echo "✅ 모두 통과" || { echo "❌ 실패 항목이 있습니다"; return 1; }
}
if (( VERIFY_ONLY )); then verify; exit $?; fi
(( DRY )) && echo "== DRY-RUN: 읽기 전용 조회만 합니다." || echo "== RDS 생성 (리전 $AWS_DEFAULT_REGION)"

echo "[1/4] DB 서브넷 그룹 (Data a·b)"
if aws rds describe-db-subnet-groups --db-subnet-group-name "$SUBNET_GROUP" >/dev/null 2>&1; then say "= $SUBNET_GROUP 이미 있음"
elif (( DRY )); then say "+ $SUBNET_GROUP 만들 예정"
else
  aws rds create-db-subnet-group --db-subnet-group-name "$SUBNET_GROUP" --db-subnet-group-description "specbox data subnets" \
    --subnet-ids "$SUBNET_DATA_DB_A" "$SUBNET_DATA_DB_B" --tags Key=Project,Value=specbox >/dev/null; say "+ $SUBNET_GROUP 생성"
fi

echo "[2/4] DB 비밀번호 (SSM SecureString $PW_PARAM)"
status=$(db_field DBInstanceStatus)
if [[ -n "$(param_type $PW_PARAM)" ]]; then say "= 이미 있음 (값은 읽지도 출력하지도 않음)"
elif [[ -n "$status" ]]; then
  echo "❌ RDS는 있는데 SSM 비밀번호가 없습니다. 자동으로 비밀번호를 바꾸지 않습니다 — 상의 후 처리하세요."; exit 1
elif (( DRY )); then say "+ 무작위 비밀번호를 만들어 SSM에 저장할 예정"
else
  umask 077; tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT          # 값이 명령행 인자(ps)에 노출되지 않게 600 임시 파일로 넘긴다
  python3 -c 'import json,secrets,string,sys
a=string.ascii_letters+string.digits
print(json.dumps({"Name":sys.argv[1],"Type":"SecureString","Value":"".join(secrets.choice(a) for _ in range(32))}))' "$PW_PARAM" > "$tmp"
  aws ssm put-parameter --cli-input-json "file://$tmp" >/dev/null || { echo "❌ SSM 저장 실패 — 랩에서 SSM Parameter Store가 막혔을 수 있음(CLAUDE.md 9절: 대체안과 사실을 WORKLOG에 기록)"; exit 1; }
  say "+ 비밀번호 저장 (출력하지 않음)"
fi

echo "[3/4] RDS 인스턴스"
if [[ -n "$status" ]]; then
  say "= $DBID 이미 있음 (상태 $status)"
  if [[ "$status" == "stopping" ]] && (( ! DRY )); then   # down.sh 직후: 중지가 끝나야 시작할 수 있다
    say "  중지 진행 중 — 끝날 때까지 대기(최대 15분)…"
    for i in $(seq 1 90); do status=$(db_field DBInstanceStatus); [[ "$status" == "stopped" ]] && break; sleep 10; done
  fi
  if [[ "$status" == "stopped" ]] && (( ! DRY )); then aws rds start-db-instance --db-instance-identifier "$DBID" >/dev/null; say "  중지 상태라 시작함"; fi
elif snap=$(q aws rds describe-db-snapshots --db-instance-identifier "$DBID" --snapshot-type manual \
    --query 'reverse(sort_by(DBSnapshots[?starts_with(DBSnapshotIdentifier,`specbox-db-final-`) && Status==`available`],&SnapshotCreateTime))[0].DBSnapshotIdentifier' 2>/dev/null) && [[ -n "$snap" && "$snap" != "None" ]]; then
  # down-rds.sh --delete 로 지운 뒤: 최신 최종 스냅샷에서 복원(데이터·마스터 비밀번호 유지, 주소는 바뀜 → 아래 4단계에서 SSM 갱신)
  if (( DRY )); then say "+ 스냅샷 $snap 에서 복원할 예정"
  else
    aws rds restore-db-instance-from-db-snapshot --db-instance-identifier "$DBID" --db-snapshot-identifier "$snap" \
      --db-instance-class db.t3.micro --db-subnet-group-name "$SUBNET_GROUP" --vpc-security-group-ids "$SG_RDS" \
      --no-publicly-accessible --no-multi-az --tags Key=Project,Value=specbox Key=Name,Value="$DBID" >/dev/null
    say "+ 스냅샷 $snap 에서 복원 요청, available 대기 중(5~15분)…"
  fi
elif (( DRY )); then say "+ $DBID 만들 예정 (mysql 8.0 / db.t3.micro / 20GB gp3 / 단일 AZ / 비공개 / 백업 보존 0일)"
else
  umask 077; tmp2=$(mktemp); trap 'rm -f "${tmp:-}" "$tmp2"' EXIT
  python3 - "$PW_PARAM" > "$tmp2" <<PY
import json, subprocess, sys
pw = subprocess.run(["aws","ssm","get-parameter","--name",sys.argv[1],"--with-decryption","--query","Parameter.Value","--output","text"],
                    capture_output=True, text=True, check=True).stdout.strip()
print(json.dumps({"DBInstanceIdentifier":"$DBID","Engine":"mysql","EngineVersion":"8.0","DBInstanceClass":"db.t3.micro",
  "AllocatedStorage":20,"StorageType":"gp3","MasterUsername":"$DB_USER","MasterUserPassword":pw,"DBName":"$DB_NAME",
  "DBSubnetGroupName":"$SUBNET_GROUP","VpcSecurityGroupIds":["$SG_RDS"],"PubliclyAccessible":False,"MultiAZ":False,
  "BackupRetentionPeriod":0,"DeletionProtection":False,"Tags":[{"Key":"Project","Value":"specbox"},{"Key":"Name","Value":"$DBID"}]}))
PY
  aws rds create-db-instance --cli-input-json "file://$tmp2" >/dev/null; say "+ $DBID 생성 요청, available 대기 중(5~10분)…"
fi
if (( ! DRY )); then wait_available; fi

echo "[4/4] 접속 주소를 SSM에 기록 ($HOST_PARAM, 비밀 아님)"
if (( DRY )); then say "+ 엔드포인트 주소 저장 예정"
else
  host=$(db_field Endpoint.Address)
  aws ssm put-parameter --name "$HOST_PARAM" --type String --value "$host" --overwrite >/dev/null; say "+ 저장됨"
  save DB_HOST_PARAM "$HOST_PARAM"
fi
if (( DRY )); then echo "== DRY-RUN 끝"; else echo; verify; fi
