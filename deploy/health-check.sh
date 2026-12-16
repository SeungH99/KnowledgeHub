#!/usr/bin/env bash
# 서버의 운영 점검. 정기 워크플로(.github/workflows/health-check.yml)가 SSM으로 실행한다. 문제가 하나라도 있으면 0이 아닌 코드로 끝나 워크플로가 실패한다(경보 대신).
#   deploy/health-check.sh
# 점검 항목(문제가 있어도 끝까지 돌아 모두 보고한다):
#   1. 디스크 사용률이 문턱(KH_DISK_WARN_PERCENT, 기본 80) 미만이다. 대상 경로는 KH_DISK_PATH(기본 /). DB와 원본 문서가 같은 디스크다.
#   2. 최근 KH_OOM_WINDOW_HOURS(기본 26)시간 안에 커널 OOM 기록이 없다. 스왑과 mem_limit이 없어 OOM killer가 ERP 프로세스를 고를 수 있다(시스템 아키텍처 8.2).
#   3. KH 컨테이너 db, backend, worker, frontend가 실행 중이고 healthy다.
#   4. S3의 kh/db/ 와 kh/originals/ 각각 가장 최근 객체가 KH_BACKUP_MAX_AGE_HOURS(기본 26)시간 안이다(매일 1회 백업이므로 하루에 지연 여유 2시간). 접두에 객체가 없으면 "백업이 하나도 없다", aws가 실패하면 "백업 목록을 읽지 못했다"(aws 종료 코드와 오류 글이 함께 나온다)로 구분해 보고한다.
# 설정: KH_BACKUP_BUCKET(필수), KH_AWS_REGION(기본 ap-southeast-2), KH_STATE_DIR.
set -uo pipefail

SERVICES=(db backend worker frontend)
problems=0

problem() { echo "문제: $*" >&2; problems=$((problems + 1)); }
ok() { echo "점검 통과: $*"; }

main() {
  local app_dir
  app_dir=$(cd "$(dirname "$0")/.." && pwd)
  cd "$app_dir"
  # shellcheck source=deploy/lib.sh
  . deploy/lib.sh

  check_disk
  check_oom
  check_containers
  check_backups

  if [ "$problems" -gt 0 ]; then
    echo "점검 실패: 문제 ${problems}건" >&2
    return 1
  fi
  echo "점검 완료: 문제 없음"
}

check_disk() {
  local path limit used
  path=$(setting KH_DISK_PATH)
  path=${path:-/}
  limit=$(setting KH_DISK_WARN_PERCENT)
  limit=${limit:-80}
  used=$(df -P "$path" 2> /dev/null | awk 'NR == 2 { print $5 }' | tr -d '%')
  if [ -z "$used" ]; then
    problem "디스크 사용률을 읽지 못했다($path)."
  elif [ "$used" -ge "$limit" ]; then
    problem "디스크 사용률 ${used}%가 문턱 ${limit}% 이상이다($path). 오래된 이미지, 스냅샷, 로그를 정리한다."
  else
    ok "디스크 사용률 ${used}% (문턱 ${limit}%, $path)"
  fi
}

check_oom() {
  local hours log
  hours=$(setting KH_OOM_WINDOW_HOURS)
  hours=${hours:-26}
  if ! log=$(journalctl -k --since "$hours hours ago" --no-pager -q 2> /dev/null); then
    problem "커널 로그를 읽지 못했다(journalctl -k). OOM 여부를 확인하지 못한다."
    return
  fi
  local hits
  hits=$(echo "$log" | grep -iE 'out of memory|oom-kill|killed process' | head -n 3 || true)
  if [ -n "$hits" ]; then
    problem "최근 ${hours}시간 안에 커널 OOM 기록이 있다: $hits"
  else
    ok "최근 ${hours}시간 커널 OOM 기록 없음"
  fi
}

check_containers() {
  local listing service line
  # compose.prod.yaml이 태그 변수를 요구하므로 마지막 배포의 태그를 쓴다.
  if ! use_last_good 2> /dev/null; then
    problem "LAST_GOOD이 없다(배포한 적이 없는 서버)."
    return
  fi
  if ! listing=$(docker compose ps --all --format '{{.Service}} {{.State}} {{.Health}}' 2> /dev/null); then
    problem "docker compose ps에 실패했다."
    return
  fi
  for service in "${SERVICES[@]}"; do
    line=$(echo "$listing" | awk -v s="$service" '$1 == s { print; exit }')
    if [ -z "$line" ]; then
      problem "컨테이너 $service가 없다."
    elif [ "$line" != "$service running healthy" ]; then
      problem "컨테이너 상태가 정상이 아니다: $line"
    else
      ok "컨테이너 $service running healthy"
    fi
  done
}

check_backups() {
  local bucket region max_age prefix newest age now
  bucket=$(setting KH_BACKUP_BUCKET)
  if [ -z "$bucket" ]; then
    problem "KH_BACKUP_BUCKET이 없어 백업을 확인하지 못한다."
    return
  fi
  region=$(setting KH_AWS_REGION)
  export AWS_DEFAULT_REGION=${region:-ap-southeast-2}
  max_age=$(setting KH_BACKUP_MAX_AGE_HOURS)
  max_age=${max_age:-26}
  now=$(date -u +%s)
  for prefix in kh/db kh/originals; do
    local listing code=0
    # aws_masked는 오류 글의 버킷 이름을 <bucket>으로 바꿔 내보낸다(서버 출력은 공개 Actions 로그에 남는다).
    listing=$(
      export TZ=UTC
      aws_masked s3 ls "s3://$bucket/$prefix/"
    ) || code=$?
    # aws s3 ls는 첫 쪽에 결과가 없으면(접두가 비었거나 없으면) 오류 없이 1로 끝난다(awscli의 ListCommand). 그래서 1은 "객체 없음"으로 읽는다. 권한 오류나 이름 오류 같은 실패는 1이 아닌 코드(v2는 252~255, v1은 255)다.
    if [ "$code" -ne 0 ] && [ "$code" -ne 1 ]; then
      problem "백업 목록을 읽지 못했다(s3://버킷/$prefix/, aws 종료 코드 $code)."
      continue
    fi
    # 줄 형식: 날짜 시각 크기 이름. 가장 최근 것을 고른다.
    newest=$(echo "$listing" | awk 'NF >= 4 { print $1 " " $2 }' | sort | tail -n 1)
    if [ -z "$newest" ]; then
      problem "백업이 하나도 없다(s3://버킷/$prefix/)."
      continue
    fi
    age=$(((now - $(date -u -d "$newest" +%s)) / 3600))
    if [ "$age" -ge "$max_age" ]; then
      problem "백업이 ${age}시간 전 것이다(문턱 ${max_age}시간, $prefix, 최근 $newest UTC)."
    else
      ok "백업 $prefix 최근 $newest UTC (${age}시간 전)"
    fi
  done
}

main "$@"
