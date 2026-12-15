#!/usr/bin/env bash
# KH DB와 원본 문서 볼륨을 S3에 올린다. 서버에서 SSM으로 실행한다(.github/workflows/backup.yml).
#   deploy/backup.sh
# 올리는 것(한 번의 실행이 같은 날짜 표시 STAMP=YYYYMMDDTHHMMSSZ를 쓴다. 둘이 한 짝이다):
#   s3://<버킷>/kh/originals/knowledgehub-originals-<STAMP>.tar.gz   원본 문서 볼륨의 tar 묶음
#   s3://<버킷>/kh/db/knowledgehub-db-<STAMP>.dump                  pg_dump --format=custom
# 순서: 잠금 -> DB 덤프 -> 원본 묶음 -> 원본 묶음 올리기 -> DB 덤프 올리기. DB 덤프를 먼저 뜨고 원본을 나중에 묶으므로 덤프의 모든 행이 가리키는 파일이 묶음 안에 있다.
# 마지막에 올리는 DB 덤프가 있으면 한 짝이 모두 올라간 것이다(복원은 두 객체가 다 있는 날짜만 쓴다).
# 이 스크립트는 S3 객체를 지우지 않는다. 7일 보관은 버킷의 수명 주기 규칙(ERP 스택 템플릿 몫, kh/db/와 kh/originals/ 접두)이 한다.
# 설정(환경 변수 또는 .env, deploy/lib.sh의 setting):
#   KH_BACKUP_BUCKET  버킷 이름(필수, ERP 스택의 출력 값을 서버 .env에 옮긴다)
#   KH_AWS_REGION     기본 ap-southeast-2
#   KH_STATE_DIR      기본 /opt/knowledgehub/state (임시 파일은 backup-tmp/에 만들고 끝나면 지운다)
# 자격 증명은 인스턴스 역할이 준다. 키를 파일이나 환경 변수에 두지 않는다.
# 출력은 공개 저장소의 Actions 로그에 남으므로 aws는 deploy/lib.sh의 aws_masked로 부르고 버킷 이름을 출력하지 않는다.
set -euo pipefail

main() {
  local app_dir
  app_dir=$(cd "$(dirname "$0")/.." && pwd)
  cd "$app_dir"
  # shellcheck source=deploy/lib.sh
  . deploy/lib.sh

  local bucket state region stamp tmp
  bucket=$(setting KH_BACKUP_BUCKET)
  [ -n "$bucket" ] || { echo "백업 실패: KH_BACKUP_BUCKET(버킷 이름)을 서버 .env에 설정하세요." >&2; return 1; }
  state=$(state_dir)
  region=$(setting KH_AWS_REGION)
  export AWS_DEFAULT_REGION=${region:-ap-southeast-2}
  stamp=$(setting KH_BACKUP_STAMP)
  stamp=${stamp:-$(date -u +%Y%m%dT%H%M%SZ)}

  # 배포와 같은 잠금을 쥐어 배포 중(마이그레이션, 컨테이너 교체)에 덤프를 뜨지 않는다.
  mkdir -p "$state"
  exec 9> "$state/deploy.lock"
  flock -w 600 9 || { echo "백업 실패: deploy.lock을 10분 넘게 얻지 못했다(배포 중일 수 있다)." >&2; return 1; }

  use_last_good || { echo "백업 실패: 배포한 적이 없는 서버다." >&2; return 1; }

  tmp=$state/backup-tmp
  rm -rf "$tmp"
  mkdir -p "$tmp"
  # 함수가 끝난 뒤(EXIT)에는 지역 변수가 사라지므로 경로를 지금 풀어 넣는다.
  # shellcheck disable=SC2064
  trap "rm -rf '$tmp'" EXIT

  local db_file=$tmp/knowledgehub-db-$stamp.dump
  local originals_file=$tmp/knowledgehub-originals-$stamp.tar.gz
  # 임시 이름으로 받고 성공했을 때만 이름을 바꾼다.
  docker compose exec -T db sh -c 'pg_dump --format=custom -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$db_file.partial" || { echo "백업 실패: DB 덤프에 실패했다." >&2; return 1; }
  [ -s "$db_file.partial" ] || { echo "백업 실패: DB 덤프가 비어 있다." >&2; return 1; }
  mv "$db_file.partial" "$db_file"

  # 원본 문서 볼륨은 backend 컨테이너에 붙어 있다(경로는 컨테이너의 KH_ORIGINAL_STORAGE_ROOT).
  docker compose exec -T backend sh -c 'tar -C "$KH_ORIGINAL_STORAGE_ROOT" -czf - .' > "$originals_file.partial" || { echo "백업 실패: 원본 문서 묶음을 만들지 못했다." >&2; return 1; }
  tar -tzf "$originals_file.partial" > /dev/null || { echo "백업 실패: 원본 문서 묶음이 올바른 tar가 아니다." >&2; return 1; }
  mv "$originals_file.partial" "$originals_file"

  aws_masked s3 cp --only-show-errors "$originals_file" "s3://$bucket/kh/originals/${originals_file##*/}" || { echo "백업 실패: 원본 문서 묶음을 올리지 못했다. DB 덤프는 올리지 않는다." >&2; return 1; }
  aws_masked s3 cp --only-show-errors "$db_file" "s3://$bucket/kh/db/${db_file##*/}" || { echo "백업 실패: DB 덤프를 올리지 못했다." >&2; return 1; }

  echo "백업 완료: $stamp (DB $(wc -c < "$db_file") 바이트, 원본 묶음 $(wc -c < "$originals_file") 바이트)"
}

main "$@"
