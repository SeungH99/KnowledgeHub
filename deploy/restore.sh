#!/usr/bin/env bash
# 백업 한 짝(DB 덤프와 원본 문서 묶음)을 받아 임시 DB와 임시 폴더에 복원하고 확인한 뒤 모두 지운다. 복원 연습용이다. 운영 DB와 운영 볼륨을 덮어쓰지 않는다.
#   deploy/restore.sh <날짜|latest>         날짜는 YYYY-MM-DD 또는 YYYYMMDD. latest는 두 객체가 다 있는 가장 최근 짝.
# 하는 일:
#   1. s3://<버킷>/kh/db/ 와 kh/originals/ 에서 같은 날짜 표시(STAMP)를 가진 짝을 고른다. 한쪽만 있는 날짜는 쓰지 않는다. 목록을 읽지 못하면(aws 실패) "백업 목록을 읽지 못했다(..., aws 종료 코드 N)"로 끝나고, 목록이 비었거나 짝이 없으면 "복원할 짝이 없다"로 끝난다.
#   2. 둘을 내려받는다(S3 객체는 지우지 않는다).
#   3. DB 컨테이너에 임시 DB(kh_restore_<STAMP>)를 만들어 pg_restore하고 확인한다: 확장 3개(vector, pg_bigm, ltree), 주요 테이블 행 수, 조직 행 있음.
#   4. 원본 묶음을 작업 폴더에 풀어 파일 수를 세고 DB의 문서 버전이 가리키는 파일이 모두 있는지 확인한다.
#   5. 실패해도 성공해도 임시 DB와 작업 폴더를 지운다.
# 설정: KH_BACKUP_BUCKET(필수), KH_AWS_REGION(기본 ap-southeast-2), KH_STATE_DIR, KH_RESTORE_ALLOW_EMPTY=1(조직이 없는 시드 전 백업도 통과시킨다).
# 출력은 공개 저장소의 Actions 로그에 남으므로 aws는 deploy/lib.sh의 aws_masked로 부르고 버킷 이름을 출력하지 않는다.
# 운영 DB로 실제 복원하는 절차는 이 스크립트가 아니라 deploy/README.md의 "수동 최후 수단"이다.
set -euo pipefail

TABLES=(organizations_organization organizations_user library_document library_documentversion library_chunk)

main() {
  local app_dir
  app_dir=$(cd "$(dirname "$0")/.." && pwd)
  cd "$app_dir"
  # shellcheck source=deploy/lib.sh
  . deploy/lib.sh

  local wanted=${1:-}
  [ -n "$wanted" ] || { echo "사용법: deploy/restore.sh <YYYY-MM-DD|YYYYMMDD|latest>" >&2; return 1; }
  local day=""
  if [ "$wanted" != latest ]; then
    day=${wanted//-/}
    case "$day" in
      [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]) ;;
      *) echo "날짜 형식이 틀렸다: $wanted (사용법: deploy/restore.sh <YYYY-MM-DD|YYYYMMDD|latest>)" >&2; return 1 ;;
    esac
  fi

  local bucket region state
  bucket=$(setting KH_BACKUP_BUCKET)
  [ -n "$bucket" ] || { echo "KH_BACKUP_BUCKET(버킷 이름)을 서버 .env에 설정하세요." >&2; return 1; }
  region=$(setting KH_AWS_REGION)
  export AWS_DEFAULT_REGION=${region:-ap-southeast-2}
  state=$(state_dir)
  use_last_good || return 1

  # 1. 짝 고르기. 이름 끝의 STAMP가 같고 두 접두에 모두 있는 것 중 가장 최근.
  local db_listing originals_listing db_names originals_names stamp="" candidate pattern='[0-9]{8}' code=0
  [ -z "$day" ] || pattern=$day
  # s3_list(lib.sh)는 접두가 비면 0과 빈 출력이고, aws가 실패하면 그 종료 코드를 돌려준다. 실패를 "복원할 짝이 없다"로 덮지 않는다.
  db_listing=$(s3_list "s3://$bucket/kh/db/") || code=$?
  if [ "$code" -ne 0 ]; then echo "백업 목록을 읽지 못했다(s3://버킷/kh/db/, aws 종료 코드 $code)." >&2; return 1; fi
  originals_listing=$(s3_list "s3://$bucket/kh/originals/") || code=$?
  if [ "$code" -ne 0 ]; then echo "백업 목록을 읽지 못했다(s3://버킷/kh/originals/, aws 종료 코드 $code)." >&2; return 1; fi
  db_names=$(printf '%s\n' "$db_listing" | awk '{print $NF}' | grep -E "^knowledgehub-db-${pattern}T[0-9]{6}Z\.dump$" | sort -r || true)
  originals_names=$(printf '%s\n' "$originals_listing" | awk '{print $NF}')
  for candidate in $db_names; do
    candidate=${candidate#knowledgehub-db-}
    candidate=${candidate%.dump}
    if echo "$originals_names" | grep -qx "knowledgehub-originals-$candidate.tar.gz"; then
      stamp=$candidate
      break
    fi
  done
  [ -n "$stamp" ] || { echo "복원할 짝이 없다: $wanted. DB 덤프와 원본 묶음이 모두 있는 날짜만 쓴다(kh/db/, kh/originals/)." >&2; return 1; }
  echo "복원할 백업: $stamp"

  local work=$state/restore-tmp
  local tmpdb=kh_restore_$(echo "$stamp" | tr 'TZ' 'tz')
  case "$tmpdb" in kh_restore_*) ;; *) echo "임시 DB 이름이 올바르지 않다: $tmpdb" >&2; return 1 ;; esac
  rm -rf "$work"
  mkdir -p "$work/originals"
  # 함수가 끝난 뒤(EXIT)에는 지역 변수가 사라지므로 값을 지금 풀어 넣는다. 임시 DB는 만들어진 뒤(표시 파일이 있을 때)에만 지운다.
  # shellcheck disable=SC2064
  trap "cleanup '$work' '$tmpdb'" EXIT

  # 2. 내려받기
  aws_masked s3 cp --only-show-errors "s3://$bucket/kh/db/knowledgehub-db-$stamp.dump" "$work/db.dump" || { echo "DB 덤프를 내려받지 못했다." >&2; return 1; }
  aws_masked s3 cp --only-show-errors "s3://$bucket/kh/originals/knowledgehub-originals-$stamp.tar.gz" "$work/originals.tar.gz" || { echo "원본 묶음을 내려받지 못했다." >&2; return 1; }

  # 3. 임시 DB에 복원. 이름이 운영 DB와 같으면 만들지 않는다.
  docker compose exec -T db sh -c '[ "$0" != "$POSTGRES_DB" ] && createdb -U "$POSTGRES_USER" "$0"' "$tmpdb" || { echo "임시 DB를 만들지 못했다." >&2; return 1; }
  touch "$work/db-created"
  docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$0" --no-owner --exit-on-error' "$tmpdb" < "$work/db.dump" || { echo "pg_restore에 실패했다." >&2; return 1; }

  local failures=0 value
  value=$(query "$tmpdb" "SELECT count(*) FROM pg_extension WHERE extname IN ('vector', 'pg_bigm', 'ltree')")
  if [ "$value" = 3 ]; then echo "확장 3개(vector, pg_bigm, ltree) 있음"; else echo "확장이 3개가 아니다: $value개 (vector, pg_bigm, ltree)" >&2; failures=$((failures + 1)); fi
  local table orgs=0 versions=0
  for table in "${TABLES[@]}"; do
    value=$(query "$tmpdb" "SELECT count(*) FROM $table")
    echo "$table: $value"
    [ "$table" != organizations_organization ] || orgs=$value
    [ "$table" != library_documentversion ] || versions=$value
  done
  if [ "$orgs" = 0 ] && [ "$(setting KH_RESTORE_ALLOW_EMPTY)" != 1 ]; then
    echo "조직 행이 없다. 빈 DB의 백업이다(시드 전이면 KH_RESTORE_ALLOW_EMPTY=1)." >&2
    failures=$((failures + 1))
  fi

  # 4. 원본 묶음: 파일 수와 DB가 가리키는 파일
  tar -xzf "$work/originals.tar.gz" -C "$work/originals" || { echo "원본 묶음을 풀지 못했다." >&2; return 1; }
  local files key keys="" missing=0 referenced=0
  files=$(find "$work/originals" -type f | wc -l | tr -d ' ')
  # 목록을 먼저 변수로 받는다. 프로세스 치환(< <(...))은 질의가 실패해도 set -e가 종료 코드를 보지 못해 통과로 셀 수 있다.
  if keys=$(query "$tmpdb" "SELECT DISTINCT k FROM (SELECT storage_key AS k FROM library_documentversion UNION SELECT html_storage_key FROM library_documentversion) AS keys WHERE k IS NOT NULL AND k <> ''"); then
    while IFS= read -r key; do
      [ -n "$key" ] || continue
      referenced=$((referenced + 1))
      if [ ! -f "$work/originals/$key" ]; then
        echo "원본 파일이 묶음에 없다: $key" >&2
        missing=$((missing + 1))
      fi
    done <<< "$keys"
    echo "원본 파일 ${files}개, DB가 가리키는 파일 ${referenced}개, 없는 파일 ${missing}개"
    [ "$missing" = 0 ] || failures=$((failures + 1))
    if [ "$versions" -gt 0 ] && [ "$referenced" = 0 ]; then
      echo "문서 버전 행이 ${versions}개인데 가리키는 원본 파일이 하나도 없다. 저장 키를 읽지 못했을 수 있다." >&2
      failures=$((failures + 1))
    fi
  else
    echo "DB가 가리키는 원본 파일 목록을 읽지 못했다. 원본 파일 확인을 통과로 세지 않는다." >&2
    failures=$((failures + 1))
  fi

  if [ "$failures" -gt 0 ]; then
    echo "복원 확인 실패: $failures건 ($stamp)" >&2
    return 1
  fi
  echo "복원 확인 통과: $stamp (임시 DB와 작업 폴더는 지운다)"
}

# 임시 DB 안에서 SQL 하나를 실행해 값만 출력한다.
query() {
  docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$0" -tA -c "$1"' "$1" "$2"
}

cleanup() {
  local work=$1 tmpdb=$2
  if [ -f "$work/db-created" ]; then
    docker compose exec -T db sh -c 'dropdb --if-exists --force -U "$POSTGRES_USER" "$0"' "$tmpdb" > /dev/null 2>&1 || echo "임시 DB $tmpdb를 지우지 못했다. 직접 지운다." >&2
  fi
  rm -rf "$work"
}

main "$@"
