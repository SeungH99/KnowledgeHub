#!/usr/bin/env bash
# deploy/backup.sh의 순서와 실패 처리를 가짜 docker, git, flock, aws로 확인한다.
#   bash deploy/tests/test_backup.sh
# 실제 컨테이너나 S3를 쓰지 않는다. 가짜 aws는 S3를 폴더로 흉내 낸다(deploy/tests/fake_aws.sh).
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

stamp=20261215T023000Z
bucket=kh-fake-backups

setup() {
  rm -rf "$work/app" "$work/bin" "$work/state" "$work/stub" "$work/s3"
  mkdir -p "$work/app/deploy" "$work/bin" "$work/state" "$work/stub/orig/org/o1/sha256" "$work/s3/$bucket"
  cp "$repo/deploy/backup.sh" "$work/app/deploy/backup.sh" 2>/dev/null || true
  cp "$repo/deploy/lib.sh" "$work/app/deploy/lib.sh" 2>/dev/null || true
  printf 'KH_STATE_DIR=%s\nKH_BACKUP_BUCKET=%s\n' "$work/state" "$bucket" > "$work/app/.env"
  echo "original bytes" > "$work/stub/orig/org/o1/sha256/abc"
  echo aaa > "$work/state/LAST_GOOD"
  : > "$work/stub/calls"
  : > "$work/aws.log"
  cp "$repo/deploy/tests/fake_aws.sh" "$work/bin/aws"

  cat > "$work/bin/git" <<'STUB'
#!/usr/bin/env bash
case "$1" in rev-parse) echo dbtree1 ;; esac
STUB
  cat > "$work/bin/docker" <<'STUB'
#!/usr/bin/env bash
# docker compose exec -T <서비스> sh -c <명령>
if [ "$1 $2" = "compose exec" ]; then
  case "$4" in
    db)
      echo "dump" >> "$STUB/calls"
      [ ! -f "$STUB/dump_fails" ] || exit 1
      if [ -f "$STUB/dump_empty" ]; then exit 0; fi
      echo "pg_dump custom format bytes" ;;
    backend)
      echo "tar" >> "$STUB/calls"
      [ ! -f "$STUB/tar_fails" ] || exit 1
      tar -czf - -C "$STUB/orig" . ;;
  esac
fi
STUB
  cat > "$work/bin/flock" <<'STUB'
#!/usr/bin/env bash
echo "flock $*" >> "$STUB/locks"
[ ! -f "$STUB/flock_fails" ]
STUB
  chmod +x "$work/bin/"*
}

backup() {
  local code=0
  env "$@" KH_BACKUP_STAMP=$stamp STUB="$work/stub" FAKE_S3_DIR="$work/s3" FAKE_AWS_LOG="$work/aws.log" PATH="$work/bin:$PATH" \
    bash "$work/app/deploy/backup.sh" > "$work/output" 2>&1 || code=$?
  echo "$code"
}
calls() { tr '\n' ';' < "$work/stub/calls"; }
uploads() { grep -o 's3 cp .* s3://[^ ]*' "$work/aws.log" | sed 's#.* s3://##' | tr '\n' ';'; }
output() { cat "$work/output"; }
db_key=kh/db/knowledgehub-db-$stamp.dump
originals_key=kh/originals/knowledgehub-originals-$stamp.tar.gz

setup
check "성공: 종료 코드" "$(backup)" 0
check "성공: 덤프 → 원본 묶음 순서로 만든다(원본이 DB 행보다 늦어야 한다)" "$(calls)" "dump;tar;"
check "성공: 원본 묶음을 먼저, DB 덤프를 나중에 올린다(DB가 있으면 한 짝이 다 올라간 것)" "$(uploads)" "$bucket/$originals_key;$bucket/$db_key;"
check "성공: DB 덤프가 버킷에 있음" "$(test -s "$work/s3/$bucket/$db_key" && echo yes || echo no)" yes
check "성공: 원본 묶음이 버킷에 있고 읽을 수 있음" "$(tar -tzf "$work/s3/$bucket/$originals_key" | grep -c 'abc')" 1
check "성공: 두 이름에 같은 날짜 표시가 들어 있음" "$(contains "$db_key$originals_key" "20261215T023000Z")" yes
check "성공: 상태 디렉터리의 deploy.lock을 잠금" "$(cat "$work/stub/locks")" "flock -w 600 9"
check "성공: 임시 파일을 남기지 않음" "$(ls "$work/state/backup-tmp" 2>/dev/null | wc -l | tr -d ' ')" 0
check "성공: S3 객체를 지우거나 동기화하지 않음" "$(grep -c 'unsupported\|s3 rm\|s3 sync\|s3api' "$work/aws.log" || true)" 0
check "성공: 리전을 지정함(기본값)" "$(contains "$(cat "$work/aws.log")" "region=ap-southeast-2")" yes
check "성공: 리전을 KH_AWS_REGION으로 바꿈" "$(backup KH_AWS_REGION=us-east-2)$(contains "$(cat "$work/aws.log")" "region=us-east-2")" "0yes"

setup
touch "$work/stub/dump_fails"
check "덤프 실패: 0이 아닌 종료 코드" "$(backup)" 1
check "덤프 실패: 올리지 않음" "$(uploads)" ""
check "덤프 실패: 임시 파일을 남기지 않음" "$(ls "$work/state/backup-tmp" 2>/dev/null | wc -l | tr -d ' ')" 0

setup
touch "$work/stub/dump_empty"
check "빈 덤프: 0이 아닌 종료 코드" "$(backup)" 1
check "빈 덤프: 올리지 않음" "$(uploads)" ""

setup
touch "$work/stub/tar_fails"
check "원본 묶음 실패: 0이 아닌 종료 코드" "$(backup)" 1
check "원본 묶음 실패: 올리지 않음(DB 덤프만 올라가 짝이 깨지지 않게)" "$(uploads)" ""

setup
check "원본 묶음 업로드 실패: 0이 아닌 종료 코드" "$(backup FAKE_AWS_FAIL=up:kh/originals/)" 1
check "원본 묶음 업로드 실패: DB 덤프를 올리지 않음" "$(uploads)" "$bucket/$originals_key;"
check "원본 묶음 업로드 실패: 임시 파일을 남기지 않음" "$(ls "$work/state/backup-tmp" 2>/dev/null | wc -l | tr -d ' ')" 0

# 실패 출력과 정상 출력에 버킷 이름을 쓰지 않는다(공개 Actions 로그에 남는다). aws의 오류 글은 남기고 버킷 이름만 가린다.
setup
check "성공 출력 검사: 종료 코드" "$(backup)" 0
check "성공 출력에 버킷 이름이 없음" "$(contains "$(output)" "$bucket")" no
setup
check "원본 업로드 실패 출력 검사: 종료 코드" "$(backup FAKE_AWS_FAIL=up:kh/originals/)" 1
check "원본 업로드 실패: 출력에 버킷 이름이 없음" "$(contains "$(output)" "$bucket")" no
check "원본 업로드 실패: aws 오류 글은 남고 버킷만 가려짐" "$(contains "$(output)" "<bucket>")" yes
setup
check "DB 업로드 실패 출력 검사: 종료 코드" "$(backup FAKE_AWS_FAIL=up:kh/db/)" 1
check "DB 업로드 실패: 출력에 버킷 이름이 없음" "$(contains "$(output)" "$bucket")" no

setup
check "DB 덤프 업로드 실패: 0이 아닌 종료 코드" "$(backup FAKE_AWS_FAIL=up:kh/db/)" 1
check "DB 덤프 업로드 실패: 실패를 알림" "$(contains "$(output)" "백업 실패")" yes
check "DB 덤프 업로드 실패: 버킷에 DB 덤프 없음" "$(test -e "$work/s3/$bucket/$db_key" && echo yes || echo no)" no

setup
sed -i '/^KH_BACKUP_BUCKET=/d' "$work/app/.env"
check "버킷 이름이 없으면 거부" "$(backup)" 1
check "버킷 이름이 없으면 덤프도 뜨지 않음" "$(calls)" ""
check "버킷 이름이 없으면 KH_BACKUP_BUCKET을 안내" "$(contains "$(output)" KH_BACKUP_BUCKET)" yes

setup
rm "$work/state/LAST_GOOD"
check "LAST_GOOD이 없으면(배포한 적 없음) 거부" "$(backup)" 1
check "LAST_GOOD이 없으면 아무것도 하지 않음" "$(calls)" ""

setup
touch "$work/stub/flock_fails"
check "잠금 시간 초과: 0이 아닌 종료 코드" "$(backup)" 1
check "잠금 시간 초과: 아무것도 하지 않음" "$(calls)" ""

finish "backup.sh 시험"
