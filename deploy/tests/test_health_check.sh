#!/usr/bin/env bash
# deploy/health-check.sh를 가짜 df, journalctl, docker, aws로 확인한다.
#   bash deploy/tests/test_health_check.sh
# 디스크 사용률, 커널 OOM 기록, KH 컨테이너 상태, 백업이 하루 안에 있었는지(DB와 원본 묶음 둘 다)를 본다. 문제가 하나라도 있으면 0이 아닌 코드다.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

bucket=kh-fake-backups

hours_ago() { date -u -d "-$1 hours" '+%Y-%m-%d %H:%M:%S'; }

setup() {
  rm -rf "$work/app" "$work/bin" "$work/state" "$work/stub" "$work/s3"
  mkdir -p "$work/app/deploy" "$work/bin" "$work/state" "$work/stub" "$work/s3/$bucket/kh/db" "$work/s3/$bucket/kh/originals"
  cp "$repo/deploy/health-check.sh" "$work/app/deploy/health-check.sh" 2>/dev/null || true
  cp "$repo/deploy/lib.sh" "$work/app/deploy/lib.sh" 2>/dev/null || true
  printf 'KH_STATE_DIR=%s\nKH_BACKUP_BUCKET=%s\n' "$work/state" "$bucket" > "$work/app/.env"
  echo aaa > "$work/state/LAST_GOOD"
  echo "knowledgehub-db-x" > "$work/s3/$bucket/kh/db/knowledgehub-db-20261215T023000Z.dump"
  echo "knowledgehub-originals-x" > "$work/s3/$bucket/kh/originals/knowledgehub-originals-20261215T023000Z.tar.gz"
  echo 41 > "$work/stub/disk"
  : > "$work/stub/oom"
  cat > "$work/stub/containers" <<'LIST'
db running healthy
backend running healthy
worker running healthy
frontend running healthy
migrate exited
LIST
  cp "$repo/deploy/tests/fake_aws.sh" "$work/bin/aws"
  cat > "$work/bin/git" <<'STUB'
#!/usr/bin/env bash
case "$1" in rev-parse) echo dbtree1 ;; esac
STUB
  cat > "$work/bin/df" <<'STUB'
#!/usr/bin/env bash
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/fake 31000000 1000 2000 $(cat "$STUB/disk")% /"
STUB
  cat > "$work/bin/journalctl" <<'STUB'
#!/usr/bin/env bash
[ ! -f "$STUB/journal_fails" ] || exit 1
cat "$STUB/oom"
STUB
  cat > "$work/bin/docker" <<'STUB'
#!/usr/bin/env bash
if [ "$1 $2" = "compose ps" ]; then
  [ ! -f "$STUB/docker_fails" ] || exit 1
  cat "$STUB/containers"
fi
STUB
  chmod +x "$work/bin/"*
}

check_health() {
  local code=0
  env "$@" STUB="$work/stub" FAKE_S3_DIR="$work/s3" FAKE_AWS_LOG="$work/aws.log" PATH="$work/bin:$PATH" \
    bash "$work/app/deploy/health-check.sh" > "$work/output" 2>&1 || code=$?
  echo "$code"
}
output() { cat "$work/output"; }

setup
check "정상: 종료 코드" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 0
check "정상: 통과 항목을 출력" "$(contains "$(output)" "점검 통과")" yes
check "정상: 마지막 줄이 요약" "$(contains "$(output | tail -n 1)" "문제 없음")" yes

setup
echo 92 > "$work/stub/disk"
check "디스크 92%: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
check "디스크 92%: 디스크 문제를 알림" "$(contains "$(output)" "디스크")" yes
echo 80 > "$work/stub/disk"
check "디스크 80%(기본 문턱 80 이상): 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
echo 79 > "$work/stub/disk"
check "디스크 79%: 통과" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 0
echo 85 > "$work/stub/disk"
check "KH_DISK_WARN_PERCENT를 올리면 85%도 통과" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)" KH_DISK_WARN_PERCENT=90)" 0

setup
echo "Dec 15 03:12:01 host kernel: Out of memory: Killed process 4242 (python) total-vm:123kB" > "$work/stub/oom"
check "커널 OOM 기록: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
check "커널 OOM 기록: OOM을 알림" "$(contains "$(output)" "OOM")" yes
setup
touch "$work/stub/journal_fails"
check "커널 로그를 읽지 못하면 실패(조용히 통과하지 않음)" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1

setup
sed -i 's/^worker running healthy/worker exited/' "$work/stub/containers"
check "worker가 멈춤: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
check "worker가 멈춤: 서비스 이름을 알림" "$(contains "$(output)" "worker")" yes
setup
sed -i 's/^backend running healthy/backend running unhealthy/' "$work/stub/containers"
check "backend가 unhealthy: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
setup
sed -i '/^frontend/d' "$work/stub/containers"
check "frontend 컨테이너가 없음: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
setup
touch "$work/stub/docker_fails"
check "docker compose ps 실패: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1

# 백업: 두 접두(kh/db/, kh/originals/)의 가장 최근 객체가 모두 하루(기본 26시간) 안이어야 한다.
setup
check "백업이 30시간 전: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 30)")" 1
check "백업이 오래됨: 백업 문제를 알림" "$(contains "$(output)" "백업")" yes
check "백업이 25시간 전: 통과(기본 26시간)" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 25)")" 0
check "KH_BACKUP_MAX_AGE_HOURS=12면 25시간 전은 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 25)" KH_BACKUP_MAX_AGE_HOURS=12)" 1
rm "$work/s3/$bucket/kh/originals/"*
check "원본 묶음 접두가 비어 있으면 실패(DB 덤프만 있어도)" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
check "원본 묶음 접두 문제: kh/originals를 알림" "$(contains "$(output)" "kh/originals")" yes
check "원본 묶음 접두가 비어 있음: 백업이 하나도 없다고 알림" "$(contains "$(output)" "백업이 하나도 없다")" yes
check "원본 묶음 접두가 비어 있음: 목록 조회 오류로 보고하지 않음" "$(contains "$(output)" "읽지 못했다")" no
check "원본 묶음 접두가 비어 있음: kh/db는 통과로 보고" "$(contains "$(output)" "점검 통과: 백업 kh/db")" yes
setup
rm "$work/s3/$bucket/kh/db/"*
check "DB 덤프 접두가 비어 있으면 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
check "DB 덤프 접두가 비어 있음: kh/db를 알림" "$(contains "$(output)" "kh/db")" yes
check "DB 덤프 접두가 비어 있음: 백업이 하나도 없다고 알림" "$(contains "$(output)" "백업이 하나도 없다")" yes
check "DB 덤프 접두가 비어 있음: 목록 조회 오류로 보고하지 않음" "$(contains "$(output)" "읽지 못했다")" no
check "DB 덤프 접두가 비어 있음: kh/originals는 통과로 보고" "$(contains "$(output)" "점검 통과: 백업 kh/originals")" yes
setup
rm -rf "$work/s3/$bucket/kh"
check "버킷 폴더가 아예 없음: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
check "버킷 폴더가 아예 없음: kh/db가 하나도 없다고 알림" "$(contains "$(output)" "백업이 하나도 없다(s3://버킷/kh/db/)")" yes
check "버킷 폴더가 아예 없음: kh/originals가 하나도 없다고 알림" "$(contains "$(output)" "백업이 하나도 없다(s3://버킷/kh/originals/)")" yes
check "버킷 폴더가 아예 없음: 목록 조회 오류로 보고하지 않음" "$(contains "$(output)" "읽지 못했다")" no
setup
check "S3 목록 조회 실패: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)" FAKE_AWS_FAIL=ls)" 1
check "S3 목록 조회 실패: 읽지 못했다고 알림" "$(contains "$(output)" "백업 목록을 읽지 못했다")" yes
check "S3 목록 조회 실패: aws 종료 코드를 알림" "$(contains "$(output)" "aws 종료 코드 254")" yes
check "S3 목록 조회 실패: aws 오류 글의 버킷 이름은 <bucket>" "$(contains "$(output)" "<bucket>")" yes
check "S3 목록 조회 실패: 진짜 버킷 이름이 출력에 없음" "$(contains "$(output)" "$bucket")" no
check "S3 목록 조회 실패: 백업이 없다고 잘못 알리지 않음" "$(contains "$(output)" "하나도 없다")" no
# 실제 aws의 실패 종료 코드는 하나가 아니다(CLI v1은 255, v2는 252~255). 1이 아닌 0이 아닌 코드는 모두 "읽지 못했다"다.
for fail_code in 255 2; do
  setup
  check "S3 목록 조회 실패(종료 코드 $fail_code): 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)" FAKE_AWS_FAIL=ls FAKE_AWS_LS_CODE=$fail_code)" 1
  check "S3 목록 조회 실패(종료 코드 $fail_code): 읽지 못했다고 알림" "$(contains "$(output)" "백업 목록을 읽지 못했다")" yes
  check "S3 목록 조회 실패(종료 코드 $fail_code): aws 종료 코드를 알림" "$(contains "$(output)" "aws 종료 코드 $fail_code)")" yes
  check "S3 목록 조회 실패(종료 코드 $fail_code): 백업이 없다고 잘못 알리지 않음" "$(contains "$(output)" "하나도 없다")" no
done
# 한 접두의 목록만 실패해도 다음 접두를 계속 본다.
setup
check "kh/db 목록만 실패: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)" FAKE_AWS_FAIL=ls:kh/db)" 1
check "kh/db 목록만 실패: kh/db를 읽지 못했다고 알림" "$(contains "$(output)" "백업 목록을 읽지 못했다(s3://버킷/kh/db/")" yes
check "kh/db 목록만 실패: kh/originals는 통과로 보고" "$(contains "$(output)" "점검 통과: 백업 kh/originals")" yes
check "kh/db 목록만 실패: 백업이 없다고 잘못 알리지 않음" "$(contains "$(output)" "하나도 없다")" no
# 접두 바로 아래에 객체가 없고 하위 접두만 있으면 aws s3 ls는 PRE 줄을 찍고 0으로 끝난다. 객체 줄이 없으므로 백업이 하나도 없는 것이다.
setup
rm "$work/s3/$bucket/kh/db/"*
mkdir "$work/s3/$bucket/kh/db/old"
echo "nested" > "$work/s3/$bucket/kh/db/old/knowledgehub-db-20261201T023000Z.dump"
check "kh/db에 하위 폴더만 있음: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
check "kh/db에 하위 폴더만 있음: 백업이 하나도 없다고 알림" "$(contains "$(output)" "백업이 하나도 없다(s3://버킷/kh/db/)")" yes
check "kh/db에 하위 폴더만 있음: 목록 조회 오류로 보고하지 않음" "$(contains "$(output)" "읽지 못했다")" no
# 가짜 aws가 실제 aws s3 ls처럼 하위 접두를 PRE 줄로 찍고 0으로 끝난다.
fake_ls_out=$(FAKE_S3_DIR="$work/s3" "$work/bin/aws" s3 ls "s3://$bucket/kh/db/" 2> /dev/null) && fake_ls_code=0 || fake_ls_code=$?
check "가짜 aws: 하위 폴더만 있는 접두의 s3 ls는 0으로 끝남" "$fake_ls_code" 0
check "가짜 aws: 하위 폴더를 PRE 줄로 찍음" "$(contains "$fake_ls_out" "PRE old/")" yes
# 가짜 aws가 실제 aws s3 ls처럼 빈 접두에서 1로 끝난다(실제 CLI는 첫 쪽에 결과가 없으면 1로 끝난다. awscli/customizations/s3/subcommands.py의 ListCommand).
setup
rm "$work/s3/$bucket/kh/db/"*
fake_ls_code=0
FAKE_S3_DIR="$work/s3" "$work/bin/aws" s3 ls "s3://$bucket/kh/db/" > /dev/null 2>&1 || fake_ls_code=$?
check "가짜 aws: 빈 접두의 s3 ls는 1로 끝남" "$fake_ls_code" 1
# 임시 파일을 만들지 못하면 aws_masked는 aws를 실행하지 않고 73으로 끝난다. 1(객체 없음)로 읽히면 안 된다.
setup
rm -f "$work/aws.log"
printf '#!/usr/bin/env bash\nexit 1\n' > "$work/bin/mktemp"
chmod +x "$work/bin/mktemp"
check "mktemp 실패: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1
check "mktemp 실패: 읽지 못했다고 알림" "$(contains "$(output)" "백업 목록을 읽지 못했다")" yes
check "mktemp 실패: aws 종료 코드 73을 알림" "$(contains "$(output)" "aws 종료 코드 73)")" yes
check "mktemp 실패: 임시 파일 문제를 알림" "$(contains "$(output)" "임시 파일을 만들지 못해 aws를 실행하지 못했다")" yes
check "mktemp 실패: 백업이 없다고 잘못 알리지 않음" "$(contains "$(output)" "하나도 없다")" no
check "mktemp 실패: aws를 실행하지 않음" "$(cat "$work/aws.log" 2> /dev/null | grep -c '^aws ' || true)" 0

# 호출 주체 ARN(계정 ID, 역할 이름, 세션 이름, 사용자 이름)은 공개 Actions 로그에 남지 않게 가린다. 값은 모두 가상이다.
# 가상 값을 변수 조각으로 이어 만든다. 저장소 검사(test_cfn_template.py의 NoRealValuesTest)가 파일 글자에서 계정 ID가 든 ARN과 인스턴스 ID 꼴을 찾기 때문이다.
fake_account=123456789012
fake_session="i-$(printf '%017d' 0)"
arn_error="An error occurred (AccessDenied): User: arn:aws:sts::${fake_account}:assumed-role/kh-fake-instance-role/${fake_session} is not authorized to perform s3:ListBucket; role arn:aws-cn:iam::${fake_account}:role/service-role/kh-fake-path-role, user \"arn:aws-us-gov:iam::${fake_account}:user/kh-fake-user\" done"
setup
check "호출 주체 ARN: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)" FAKE_AWS_FAIL=ls "FAKE_AWS_LS_ERROR=$arn_error")" 1
for secret in "$fake_account" kh-fake-instance-role "$fake_session" kh-fake-user kh-fake-path-role; do
  check "호출 주체 ARN: 출력에 $secret가 없음" "$(contains "$(output)" "$secret")" no
done
for masked in "<account>" "<role>" "<session>" "<user>"; do
  check "호출 주체 ARN: 출력에 $masked가 있음" "$(contains "$(output)" "$masked")" yes
done
check "호출 주체 ARN: sts ARN의 꼴이 남음" "$(contains "$(output)" "arn:aws:sts::<account>:assumed-role/<role>/<session> is not authorized")" yes
check "호출 주체 ARN: 경로가 있는 역할 ARN의 꼴이 남음" "$(contains "$(output)" "arn:aws-cn:iam::<account>:role/<role> user")" yes
check "호출 주체 ARN: 따옴표 안의 사용자 ARN의 꼴이 남음" "$(contains "$(output)" "\"arn:aws-us-gov:iam::<account>:user/<user>\" done")" yes
check "호출 주체 ARN: ARN 뒤의 글이 남음" "$(contains "$(output)" "is not authorized to perform s3:ListBucket")" yes
# 이름에 쉼표가 올 수 있다. 쉼표에서 끊으면 뒤쪽 이름이 로그에 남는다.
setup
check_health FAKE_AWS_LS_TIME="$(hours_ago 3)" FAKE_AWS_FAIL=ls "FAKE_AWS_LS_ERROR=User: arn:aws:sts::${fake_account}:assumed-role/kh-fake-instance-role/sess-a,sess-b is not authorized" > /dev/null
check "쉼표가 든 세션 이름: 쉼표 뒤까지 통째로 가려짐" "$(contains "$(output)" "sess-b")" no
check "쉼표가 든 세션 이름: 가린 꼴이 남음" "$(contains "$(output)" "assumed-role/<role>/<session> is not authorized")" yes
# ARN이 아닌 12자리 숫자는 건드리지 않는다.
setup
check_health FAKE_AWS_LS_TIME="$(hours_ago 3)" FAKE_AWS_FAIL=ls "FAKE_AWS_LS_ERROR=request ${fake_account} failed" > /dev/null
check "ARN이 아닌 12자리 숫자: 그대로 남음" "$(contains "$(output)" "request ${fake_account} failed")" yes
# 세 꼴 밖의 ARN도 계정 ID 자리만 가리고 리소스 부분은 남긴다. 계정 ID 자리가 빈 ARN(S3)은 그대로 남는다.
setup
check_health FAKE_AWS_LS_TIME="$(hours_ago 3)" FAKE_AWS_FAIL=ls "FAKE_AWS_LS_ERROR=key arn:aws:kms:ap-southeast-2:${fake_account}:key/kh-fake-key-id root arn:aws:iam::${fake_account}:root fed arn:aws:sts::${fake_account}:federated-user/kh-fake-fed-user s3 arn:aws:s3:::kh-other-fake-bucket end" > /dev/null
check "그 밖의 ARN: 출력에 계정 ID가 없음" "$(contains "$(output)" "$fake_account")" no
check "KMS 키 ARN: 리전과 리소스 종류가 남고 계정 ID만 가려짐" "$(contains "$(output)" "arn:aws:kms:ap-southeast-2:<account>:key/kh-fake-key-id")" yes
check "iam root ARN: 계정 ID만 가려짐" "$(contains "$(output)" "arn:aws:iam::<account>:root")" yes
check "sts federated-user ARN: 계정 ID만 가려짐" "$(contains "$(output)" "arn:aws:sts::<account>:federated-user/kh-fake-fed-user")" yes
check "계정 ID 자리가 빈 ARN(S3): 그대로 남음" "$(contains "$(output)" "arn:aws:s3:::kh-other-fake-bucket end")" yes

setup
sed -i '/^KH_BACKUP_BUCKET=/d' "$work/app/.env"
check "버킷 이름이 없으면 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 3)")" 1

# 문제가 여러 개면 모두 보고한다.
setup
echo 95 > "$work/stub/disk"
echo "kernel: oom-kill:constraint=CONSTRAINT_NONE" > "$work/stub/oom"
check "문제가 여러 개: 실패" "$(check_health FAKE_AWS_LS_TIME="$(hours_ago 40)")" 1
check "문제가 여러 개: 디스크, OOM, 백업을 모두 알림" "$(contains "$(output)" "디스크")$(contains "$(output)" "OOM")$(contains "$(output)" "백업")" yesyesyes

finish "health-check.sh 시험"
