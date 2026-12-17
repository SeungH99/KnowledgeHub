#!/usr/bin/env bash
# 첫 배포 뒤에 한 번 하는 시드. 배포마다 돌지 않는다(deploy.sh는 부르지 않는다). 서버에서 SSM 세션이나 SSM 명령으로 실행한다.
#   deploy/first-seed.sh --yes
# 하는 일: seed_demo(가상 조직과 계정, 비밀번호는 서버 .env의 DEMO_PASSWORD) -> seed_questions -> seed_corpus(가상 문서 86건 업로드와 색인) -> 질의 스모크(full).
# 주의: seed_corpus의 색인은 실제 Voyage 임베딩 호출을 한다(서버 .env의 VOYAGE_API_KEY). 질의 스모크는 실제 Anthropic 호출 1건에서 최대 3건이다(ANTHROPIC_API_KEY).
# 두 번 돌려도 같다(이미 있는 행과 문서는 바꾸지 않는다). 그래서 --yes 없이는 실행하지 않는다.
# 설정: DEMO_PASSWORD(필수, 저장소의 공개 예제 값이면 seed_demo가 거부한다), KH_HOST 또는 SMOKE_BASE_URL.
set -euo pipefail

main() {
  if [ "${1:-}" != "--yes" ]; then
    echo "이 스크립트는 실제 Voyage 임베딩 호출(시드 코퍼스 색인)과 Anthropic 호출 1건에서 최대 3건(질의 스모크)을 한다." >&2
    echo "계속하려면: deploy/first-seed.sh --yes" >&2
    return 1
  fi
  local app_dir
  app_dir=$(cd "$(dirname "$0")/.." && pwd)
  cd "$app_dir"
  # shellcheck source=deploy/lib.sh
  . deploy/lib.sh

  local state password host base_url
  state=$(state_dir)
  password=$(setting DEMO_PASSWORD)
  [ -n "$password" ] || { echo "서버 .env에 DEMO_PASSWORD를 설정하세요(공개 예제 값이 아닌 값)." >&2; return 1; }
  host=$(setting KH_HOST)
  base_url=$(setting SMOKE_BASE_URL)
  base_url=${base_url:-https://$host}
  [ "$base_url" != "https://" ] || { echo "서버 .env에 KH_HOST를 설정하세요." >&2; return 1; }

  mkdir -p "$state"
  exec 9> "$state/deploy.lock"
  flock -w 600 9 || { echo "deploy.lock을 10분 넘게 얻지 못했다(배포 중일 수 있다)." >&2; return 1; }
  use_last_good || { echo "배포한 적이 없는 서버다. 먼저 배포한다." >&2; return 1; }

  docker compose exec -T backend python manage.py seed_demo
  docker compose exec -T backend python manage.py seed_questions
  docker compose exec -T backend python manage.py seed_corpus

  SMOKE_MODE=full SMOKE_USERNAME=$(setting KH_SMOKE_USERNAME) SMOKE_PASSWORD=$password SMOKE_ERP_URL=$(setting KH_SMOKE_ERP_URL) deploy/smoke.sh "$base_url"
  echo "시드 완료"
}

main "$@"
