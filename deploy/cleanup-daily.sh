#!/usr/bin/env bash
# 매일 정리(manage.py cleanup_daily)를 서버에서 실행한다. 정기 워크플로(.github/workflows/cleanup-daily.yml)가 SSM으로 부른다.
#   deploy/cleanup-daily.sh
# deploy.lock을 쥐고 마지막으로 배포한 이미지의 backend 컨테이너 안에서 실행한다(배포 중에는 기다린다). cleanup_daily는 한 단계가 실패해도 뒤 단계를 돌고
# 마지막에 0이 아닌 코드로 끝나므로(시스템 아키텍처 8.1 이슈 11 구현 메모), 이 스크립트도 실패로 끝나 워크플로가 빨개진다.
set -euo pipefail

main() {
  local app_dir
  app_dir=$(cd "$(dirname "$0")/.." && pwd)
  cd "$app_dir"
  # shellcheck source=deploy/lib.sh
  . deploy/lib.sh

  local state
  state=$(state_dir)
  mkdir -p "$state"
  exec 9> "$state/deploy.lock"
  flock -w 600 9 || { echo "정리 실패: deploy.lock을 10분 넘게 얻지 못했다(배포 중일 수 있다)." >&2; return 1; }
  use_last_good || { echo "정리 실패: 배포한 적이 없는 서버다." >&2; return 1; }

  docker compose exec -T backend python manage.py cleanup_daily || { echo "정리 실패: cleanup_daily가 0이 아닌 코드로 끝났다(위 출력의 failed 단계를 확인한다)." >&2; return 1; }
  echo "정리 완료"
}

main "$@"
