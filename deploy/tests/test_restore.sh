#!/usr/bin/env bash
# deploy/restore.sh의 짝 고르기, 순서, 확인, 정리를 가짜 docker, git, aws로 확인한다.
#   bash deploy/tests/test_restore.sh
# 실제 DB 복원은 test_backup_restore_stack.sh가 가짜 백엔드 스택의 진짜 PG로 확인한다.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

bucket=kh-fake-backups
old=20261213T023000Z
new=20261214T023000Z
orphan=20261215T023000Z

# 가짜 S3에 한 짝을 둔다: put_pair <STAMP>. 원본 묶음 안에는 파일 하나(org/o1/sha256/abc)가 있다.
put_pair() {
  mkdir -p "$work/s3/$bucket/kh/db" "$work/s3/$bucket/kh/originals"
  echo "dump $1" > "$work/s3/$bucket/kh/db/knowledgehub-db-$1.dump"
  tar -czf "$work/s3/$bucket/kh/originals/knowledgehub-originals-$1.tar.gz" -C "$work/stub/orig" .
}

setup() {
  rm -rf "$work/app" "$work/bin" "$work/state" "$work/stub" "$work/s3"
  mkdir -p "$work/app/deploy" "$work/bin" "$work/state" "$work/stub/orig/org/o1/sha256"
  cp "$repo/deploy/restore.sh" "$work/app/deploy/restore.sh" 2>/dev/null || true
  cp "$repo/deploy/lib.sh" "$work/app/deploy/lib.sh" 2>/dev/null || true
  printf 'KH_STATE_DIR=%s\nKH_BACKUP_BUCKET=%s\n' "$work/state" "$bucket" > "$work/app/.env"
  echo "original bytes" > "$work/stub/orig/org/o1/sha256/abc"
  echo aaa > "$work/state/LAST_GOOD"
  : > "$work/stub/calls"
  : > "$work/aws.log"
  # 복원한 DB에서 보이는 값(가짜 psql 답)
  echo 3 > "$work/stub/ext_count"
  echo 2 > "$work/stub/count_organizations_organization"
  for table in organizations_user library_document library_documentversion library_chunk; do echo 5 > "$work/stub/count_$table"; done
  printf 'org/o1/sha256/abc\n' > "$work/stub/keys"
  cp "$repo/deploy/tests/fake_aws.sh" "$work/bin/aws"
  put_pair "$old"
  put_pair "$new"
  # 짝이 아닌 것: DB 덤프만 있는 날짜(원본 묶음 업로드가 실패하지 않았다면 생기지 않지만 DB만 있는 경우를 가려야 한다)와 원본 묶음만 있는 날짜
  echo "dump $orphan" > "$work/s3/$bucket/kh/db/knowledgehub-db-$orphan.dump"
  echo "orphan" > "$work/s3/$bucket/kh/originals/knowledgehub-originals-20261216T023000Z.tar.gz"

  cat > "$work/bin/git" <<'STUB'
#!/usr/bin/env bash
case "$1" in rev-parse) echo dbtree1 ;; esac
STUB
  cat > "$work/bin/docker" <<'STUB'
#!/usr/bin/env bash
# docker compose exec -T db sh -c <스크립트> <$0> [<$1>]
[ "$1 $2 $3 $4" = "compose exec -T db" ] || exit 0
script=$7
name=${8:-}
case "$script" in
  *createdb*) echo "createdb $name" >> "$STUB/calls" ;;
  *pg_restore*)
    cat > "$STUB/restored" # 표준 입력(덤프)을 받는다
    echo "pg_restore $name $(cat "$STUB/restored")" >> "$STUB/calls"
    [ ! -f "$STUB/restore_fails" ] ;;
  *dropdb*) echo "dropdb $name" >> "$STUB/calls" ;;
  *psql*)
    sql=${9:-}
    case "$sql" in
      *pg_extension*) cat "$STUB/ext_count" ;;
      *storage_key*)
        [ ! -f "$STUB/keys_fail" ] || exit 1
        cat "$STUB/keys" ;;
      *"count(*) FROM "*) table=${sql##*FROM }; cat "$STUB/count_$table" ;;
    esac ;;
esac
STUB
  cat > "$work/bin/flock" <<'STUB'
#!/usr/bin/env bash
[ ! -f "$STUB/flock_fails" ]
STUB
  chmod +x "$work/bin/"*
}

restore() {
  local code=0
  env "$@" STUB="$work/stub" FAKE_S3_DIR="$work/s3" FAKE_AWS_LOG="$work/aws.log" PATH="$work/bin:$PATH" \
    bash "$work/app/deploy/restore.sh" "${ARGS[@]}" > "$work/output" 2>&1 || code=$?
  echo "$code"
}
calls() { tr '\n' ';' < "$work/stub/calls"; }
output() { cat "$work/output"; }
tmpdb() { echo "kh_restore_$(echo "$1" | tr 'TZ' 'tz')"; }

setup
ARGS=(2026-12-14)
check "날짜로 복원: 종료 코드" "$(restore)" 0
check "날짜로 복원: 임시 DB 만들기 → 복원 → 지우기 순서" "$(calls)" "createdb $(tmpdb $new);pg_restore $(tmpdb $new) dump $new;dropdb $(tmpdb $new);"
check "날짜로 복원: 확인 결과를 출력(확장 3개)" "$(contains "$(output)" "확장 3개")" yes
check "날짜로 복원: 주요 테이블 행 수를 출력" "$(contains "$(output)" "organizations_organization: 2")" yes
check "날짜로 복원: 원본 파일 확인을 출력" "$(contains "$(output)" "원본 파일 1개")" yes
check "날짜로 복원: 마지막 줄이 복원 확인 통과" "$(contains "$(output | tail -n 1)" "복원 확인 통과")" yes
check "날짜로 복원: 작업 폴더를 지움" "$(ls "$work/state/restore-tmp" 2>/dev/null | wc -l | tr -d ' ')" 0
check "복원: 운영 DB 이름이나 운영 볼륨을 건드리지 않음(임시 DB 이름만 씀)" "$(grep -c -v 'kh_restore_' "$work/stub/calls" || true)" 0
check "복원: S3 객체를 지우지 않음" "$(grep -c 'unsupported' "$work/aws.log" || true)" 0

ARGS=(20261213)
check "YYYYMMDD 형식도 받음" "$(restore)" 0
check "YYYYMMDD: 그 날짜의 짝을 씀" "$(contains "$(calls)" "dump $old")" yes

ARGS=(latest)
check "latest: 종료 코드" "$(restore)" 0
check "latest: 두 객체가 다 있는 가장 최근 짝(DB만 있는 날짜와 원본만 있는 날짜는 건너뜀)" "$(contains "$(calls)" "dump $new")" yes

ARGS=(2026-12-15)
: > "$work/stub/calls"
check "DB 덤프만 있는 날짜: 거부" "$(restore)" 1
check "DB 덤프만 있는 날짜: 짝이 없다고 알림" "$(contains "$(output)" "짝")" yes
check "DB 덤프만 있는 날짜: 임시 DB를 만들지 않음" "$(grep -c createdb "$work/stub/calls" || true)" 0

ARGS=(2026-01-01)
check "없는 날짜: 거부" "$(restore)" 1
ARGS=(not-a-date)
check "날짜 형식이 틀리면 거부" "$(restore)" 1
ARGS=()
check "인자가 없으면 거부" "$(restore)" 1
check "인자가 없으면 사용법을 알림" "$(contains "$(output)" "사용법")" yes

setup
ARGS=(2026-12-14)
echo 2 > "$work/stub/ext_count"
check "확장이 3개가 아니면 실패" "$(restore)" 1
check "확장 부족: 알림" "$(contains "$(output)" "확장")" yes
check "확장 부족: 임시 DB는 그래도 지움" "$(contains "$(calls)" "dropdb $(tmpdb $new)")" yes

setup
echo 0 > "$work/stub/count_organizations_organization"
check "조직 행이 0이면 실패" "$(restore)" 1
check "KH_RESTORE_ALLOW_EMPTY=1이면 빈 DB도 통과(시드 전 백업)" "$(restore KH_RESTORE_ALLOW_EMPTY=1)" 0

setup
printf 'org/o1/sha256/abc\norg/o1/sha256/missing\n' > "$work/stub/keys"
check "DB가 가리키는 원본 파일이 묶음에 없으면 실패" "$(restore)" 1
check "원본 파일 없음: 없는 파일 이름을 알림" "$(contains "$(output)" "org/o1/sha256/missing")" yes
check "원본 파일 없음: 임시 DB는 그래도 지움" "$(contains "$(calls)" "dropdb")" yes

# DB가 가리키는 원본 파일 목록 질의가 실패하면 통과로 세지 않는다.
setup
touch "$work/stub/keys_fail"
check "파일 목록 질의 실패: 0이 아닌 종료 코드" "$(restore)" 1
check "파일 목록 질의 실패: 복원 확인 통과라고 하지 않음" "$(contains "$(output)" "복원 확인 통과")" no
check "파일 목록 질의 실패: 이유를 알림" "$(contains "$(output)" "원본 파일 목록")" yes
check "파일 목록 질의 실패: 임시 DB는 그래도 지움" "$(contains "$(calls)" "dropdb")" yes

# 문서 버전 행이 있는데 가리키는 파일이 0개면 이상한 것이다(저장 키 열이 비었거나 질의가 틀림).
setup
: > "$work/stub/keys"
check "버전 행은 있는데 가리키는 파일이 0개: 실패" "$(restore)" 1
check "버전 행은 있는데 가리키는 파일이 0개: 이유를 알림" "$(contains "$(output)" "가리키는 원본 파일이 하나도 없다")" yes
echo 0 > "$work/stub/count_library_documentversion"
check "버전 행이 0개이면 가리키는 파일이 0개여도 통과" "$(restore)" 0

# 실패 출력과 정상 출력에 버킷 이름을 쓰지 않는다(공개 Actions 로그에 남는다).
setup
ARGS=(2026-12-14)
restore > /dev/null
check "정상 경로 출력에 버킷 이름이 없음" "$(contains "$(output)" "$bucket")" no
setup
check "DB 덤프 내려받기 실패: 종료 코드" "$(restore FAKE_AWS_FAIL=down:kh/db/)" 1
check "DB 덤프 내려받기 실패: 출력에 버킷 이름이 없음" "$(contains "$(output)" "$bucket")" no
check "DB 덤프 내려받기 실패: aws 오류 글은 남고 버킷만 가려짐" "$(contains "$(output)" "<bucket>")" yes
setup
check "원본 묶음 내려받기 실패: 종료 코드" "$(restore FAKE_AWS_FAIL=down:kh/originals/)" 1
check "원본 묶음 내려받기 실패: 출력에 버킷 이름이 없음" "$(contains "$(output)" "$bucket")" no
setup
check "목록 조회 실패(버킷 이름 검사): 종료 코드" "$(restore FAKE_AWS_FAIL=ls)" 1
check "목록 조회 실패: 출력에 버킷 이름이 없음" "$(contains "$(output)" "$bucket")" no

setup
touch "$work/stub/restore_fails"
check "pg_restore 실패: 0이 아닌 종료 코드" "$(restore)" 1
check "pg_restore 실패: 임시 DB는 그래도 지움" "$(contains "$(calls)" "dropdb")" yes

setup
check "내려받기 실패: 0이 아닌 종료 코드" "$(restore FAKE_AWS_FAIL=down:kh/db/)" 1
check "내려받기 실패: 임시 DB를 만들지 않음" "$(calls)" ""
check "내려받기 실패: 작업 폴더를 지움" "$(ls "$work/state/restore-tmp" 2>/dev/null | wc -l | tr -d ' ')" 0

setup
check "목록 조회 실패: 0이 아닌 종료 코드" "$(restore FAKE_AWS_FAIL=ls)" 1

# 목록 조회가 실패하면 "복원할 짝이 없다"가 아니라 "백업 목록을 읽지 못했다"로 끝나고, 아무것도 내려받거나 복원하지 않는다.
setup
ARGS=(latest)
check "목록 조회 실패(읽지 못했다): 종료 코드" "$(restore FAKE_AWS_FAIL=ls)" 1
check "목록 조회 실패: 백업 목록을 읽지 못했다고 알림" "$(contains "$(output)" "백업 목록을 읽지 못했다")" yes
check "목록 조회 실패: aws 종료 코드를 알림" "$(contains "$(output)" "aws 종료 코드 254)")" yes
check "목록 조회 실패: 버킷 이름은 <bucket>" "$(contains "$(output)" "<bucket>")" yes
check "목록 조회 실패: 진짜 버킷 이름이 출력에 없음" "$(contains "$(output)" "$bucket")" no
check "목록 조회 실패: 짝이 없다고 잘못 알리지 않음" "$(contains "$(output)" "복원할 짝이 없다")" no
check "목록 조회 실패: docker를 부르지 않음" "$(calls)" ""
check "목록 조회 실패: 내려받지 않음" "$(grep -c ' s3 cp ' "$work/aws.log" || true)" 0
check "목록 조회 실패: 작업 폴더를 만들지 않음" "$(ls "$work/state/restore-tmp" 2>/dev/null | wc -l | tr -d ' ')" 0
# 한 접두만 실패해도 짝을 고르지 않는다.
setup
check "kh/originals 목록만 실패: 종료 코드" "$(restore FAKE_AWS_FAIL=ls:kh/originals)" 1
check "kh/originals 목록만 실패: kh/originals를 읽지 못했다고 알림" "$(contains "$(output)" "백업 목록을 읽지 못했다(s3://버킷/kh/originals/")" yes
check "kh/originals 목록만 실패: 짝이 없다고 잘못 알리지 않음" "$(contains "$(output)" "복원할 짝이 없다")" no
check "kh/originals 목록만 실패: docker를 부르지 않음" "$(calls)" ""
setup
check "kh/db 목록만 실패: 종료 코드" "$(restore FAKE_AWS_FAIL=ls:kh/db)" 1
check "kh/db 목록만 실패: kh/db를 읽지 못했다고 알림" "$(contains "$(output)" "백업 목록을 읽지 못했다(s3://버킷/kh/db/")" yes
# 두 접두가 모두 비어 있으면(aws s3 ls는 종료 코드 1) 읽지 못한 것이 아니라 짝이 없는 것이다.
setup
rm -rf "$work/s3/$bucket/kh"
check "두 접두가 모두 비어 있음: 종료 코드" "$(restore)" 1
check "두 접두가 모두 비어 있음: 복원할 짝이 없다고 알림" "$(contains "$(output)" "복원할 짝이 없다")" yes
check "두 접두가 모두 비어 있음: 읽지 못했다고 알리지 않음" "$(contains "$(output)" "읽지 못했다")" no
check "두 접두가 모두 비어 있음: docker를 부르지 않음" "$(calls)" ""
# 한 접두만 비어 있어도(aws s3 ls는 종료 코드 1) 읽지 못한 것이 아니라 짝이 없는 것이다.
setup
rm -rf "$work/s3/$bucket/kh/originals"
check "kh/originals만 비어 있음: 종료 코드" "$(restore)" 1
check "kh/originals만 비어 있음: 복원할 짝이 없다고 알림" "$(contains "$(output)" "복원할 짝이 없다")" yes
check "kh/originals만 비어 있음: 읽지 못했다고 알리지 않음" "$(contains "$(output)" "읽지 못했다")" no
check "kh/originals만 비어 있음: docker를 부르지 않음" "$(calls)" ""
# 임시 파일을 만들지 못하면(aws_masked가 73으로 끝남) 복원 경로도 읽지 못한 것으로 보고하고 아무것도 하지 않는다.
setup
printf '#!/usr/bin/env bash\nexit 1\n' > "$work/bin/mktemp"
chmod +x "$work/bin/mktemp"
check "mktemp 실패: 종료 코드" "$(restore)" 1
check "mktemp 실패: 백업 목록을 읽지 못했다고 알리고 aws 종료 코드 73을 알림" "$(contains "$(output)" "백업 목록을 읽지 못했다(s3://버킷/kh/db/, aws 종료 코드 73)")" yes
check "mktemp 실패: 임시 파일 문제를 알림" "$(contains "$(output)" "임시 파일을 만들지 못해 aws를 실행하지 못했다")" yes
check "mktemp 실패: 복원할 짝이 없다고 잘못 알리지 않음" "$(contains "$(output)" "복원할 짝이 없다")" no
check "mktemp 실패: docker를 부르지 않음" "$(calls)" ""
check "mktemp 실패: aws를 실행하지 않음" "$(cat "$work/aws.log" | grep -c '^aws ' || true)" 0

setup
sed -i '/^KH_BACKUP_BUCKET=/d' "$work/app/.env"
check "버킷 이름이 없으면 거부" "$(restore)" 1

finish "restore.sh 시험"
