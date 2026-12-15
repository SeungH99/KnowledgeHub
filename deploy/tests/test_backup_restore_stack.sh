#!/usr/bin/env bash
# backup.sh와 restore.sh를 떠 있는 가짜 백엔드 스택(진짜 PostgreSQL과 원본 볼륨)에서 끝까지 돌린다. S3만 가짜 aws(폴더)다.
#   docker compose up --build --detach --wait 와 seed_demo, seed_corpus를 마친 스택에서: bash deploy/tests/test_backup_restore_stack.sh
# 하는 일: 덤프 -> 원본 묶음 -> (가짜) 업로드 -> 내려받기 -> 임시 DB 복원 -> 확장 3개·행 수·원본 파일 확인 -> 임시 DB 삭제.
# 운영 DB는 읽기만 한다. 저장소의 .env는 읽지 않는다(스크립트는 임시 앱 디렉터리와 가짜 .env로 돌린다). 실제 AWS, Voyage, Anthropic을 쓰지 않는다.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

bucket=kh-fake-backups
mkdir -p "$work/app/deploy" "$work/bin" "$work/state" "$work/s3/$bucket"
for script in backup.sh restore.sh lib.sh; do cp "$repo/deploy/$script" "$work/app/deploy/$script"; done
printf 'KH_STATE_DIR=%s\nKH_BACKUP_BUCKET=%s\n' "$work/state" "$bucket" > "$work/app/.env"
echo stack-test > "$work/state/LAST_GOOD"
cp "$repo/deploy/tests/fake_aws.sh" "$work/bin/aws"
# git은 태그 계산(rev-parse)에만 쓰이고 개발 compose는 태그 변수를 쓰지 않는다.
printf '#!/usr/bin/env bash\ncase "$1" in rev-parse) echo dbtree1 ;; esac\n' > "$work/bin/git"
# flock은 Windows의 Git Bash에 없다. 잠금은 deploy.sh 시험이 본다.
printf '#!/usr/bin/env bash\nexit 0\n' > "$work/bin/flock"
chmod +x "$work/bin/"*

# 개발 compose 파일로 이미 떠 있는 스택에 붙는다(COMPOSE_PROJECT_NAME은 환경에서 이어받는다).
export COMPOSE_FILE="$repo/compose.yaml"
export PATH="$work/bin:$PATH" FAKE_S3_DIR="$work/s3" FAKE_AWS_LOG="$work/aws.log"

sql() { docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -c "$0"' "$1"; }
temp_dbs() { docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d postgres -tA -c "SELECT count(*) FROM pg_database WHERE datname LIKE '"'"'kh_restore_%'"'"'"'; }

orgs_before=$(sql "SELECT count(*) FROM organizations_organization")
check "시험 준비: 운영 DB에 조직 행이 있음(seed_demo를 먼저 돌린다)" "$([ "$orgs_before" -gt 0 ] && echo yes || echo no)" yes

code=0
bash "$work/app/deploy/backup.sh" > "$work/backup.out" 2>&1 || code=$?
check "백업: 종료 코드" "$code" 0
check "백업: DB 덤프가 kh/db/에 올라감" "$(ls "$work/s3/$bucket/kh/db" | grep -c '^knowledgehub-db-.*\.dump$')" 1
check "백업: 원본 묶음이 kh/originals/에 올라감" "$(ls "$work/s3/$bucket/kh/originals" | grep -c '^knowledgehub-originals-.*\.tar\.gz$')" 1
check "백업: 두 이름의 날짜 표시가 같음" "$(ls "$work/s3/$bucket/kh/db" "$work/s3/$bucket/kh/originals" | grep -o '[0-9]\{8\}T[0-9]\{6\}Z' | sort -u | wc -l | tr -d ' ')" 1
check "백업: 진짜 pg_dump 형식(PGDMP)" "$(head -c 5 "$work/s3/$bucket/kh/db/"*.dump)" PGDMP
check "백업: 작업 폴더를 남기지 않음" "$(ls "$work/state/backup-tmp" 2>/dev/null | wc -l | tr -d ' ')" 0

code=0
bash "$work/app/deploy/restore.sh" latest > "$work/restore.out" 2>&1 || code=$?
cat "$work/restore.out"
check "복원: 종료 코드" "$code" 0
check "복원: 확장 3개 확인" "$(contains "$(cat "$work/restore.out")" "확장 3개(vector, pg_bigm, ltree) 있음")" yes
check "복원: 조직 행 수가 운영 DB와 같음" "$(contains "$(cat "$work/restore.out")" "organizations_organization: $orgs_before")" yes
check "복원: 마지막 줄이 복원 확인 통과" "$(contains "$(tail -n 1 "$work/restore.out")" "복원 확인 통과")" yes
# 가리키는 파일 수가 0이면 "모두 있음"이 빈 목록 때문에 통과한 것일 수 있다. 시드 데이터에는 원본 파일이 있는 문서 버전이 있다.
pointed=$(sed -n 's/^원본 파일 [0-9]*개, DB가 가리키는 파일 \([0-9]*\)개.*/\1/p' "$work/restore.out")
check "복원: DB가 가리키는 원본 파일이 1개 이상" "$([ "${pointed:-0}" -gt 0 ] && echo yes || echo no)" yes
check "복원: 임시 DB를 지움" "$(temp_dbs)" 0
check "복원: 운영 DB의 조직 행 수가 그대로" "$(sql "SELECT count(*) FROM organizations_organization")" "$orgs_before"
check "복원: 작업 폴더를 지움" "$(ls "$work/state/restore-tmp" 2>/dev/null | wc -l | tr -d ' ')" 0

# 깨진 DB 덤프로는 복원에 실패하고 임시 DB가 남지 않는다.
dump=$(ls "$work/s3/$bucket/kh/db/"*.dump)
head -c 100 "$dump" > "$dump.cut" && mv "$dump.cut" "$dump"
code=0
bash "$work/app/deploy/restore.sh" latest > "$work/restore-bad.out" 2>&1 || code=$?
check "깨진 덤프: 복원 실패" "$code" 1
check "깨진 덤프: 임시 DB가 남지 않음" "$(temp_dbs)" 0

finish "백업·복원 스택 시험"
