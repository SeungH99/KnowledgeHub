#!/usr/bin/env bash
# compose.prod.yaml을 가짜 환경 변수로 풀어 운영 구성을 확인한다.
#   bash deploy/tests/test_compose_prod.sh
# 컨테이너를 만들거나 .env를 읽지 않는다. docker compose config만 실행하고 결과를 jq로 본다.
# 필요한 것: docker compose(2.24.4 이상, !reset 태그), jq.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
cd "$repo"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# 빈 env 파일을 지정해 저장소의 .env를 읽지 않는다. 값은 모두 아래 가짜 값이다.
: > "$work/empty.env"

# 모두 가짜 값이다. 도메인은 예약 주소(example.test)다.
fake_env=(
  POSTGRES_PASSWORD=fake-db-password
  DJANGO_SECRET_KEY=fake-django-secret-key
  DJANGO_ALLOWED_HOSTS=kh.example.test,kh-backend
  DJANGO_CSRF_TRUSTED_ORIGINS=https://kh.example.test
  KH_IMAGE_PREFIX=ghcr.io/example/knowledgehub
  KH_TAG=0123abcd
  KH_DB_TAG=4567ef01
  KH_EMBEDDING_BACKEND=voyage
  KH_GENERATION_BACKEND=anthropic
)

# 가짜 환경 변수에서 이름 하나를 뺄 수 있다: render [뺄 이름] [추가 NAME=값...]
render() {
  local skip=${1:-} entry
  shift || true
  local env_args=()
  for entry in "${fake_env[@]}"; do
    [ "${entry%%=*}" = "$skip" ] || env_args+=("$entry")
  done
  env "${env_args[@]}" "$@" docker compose --env-file "$work/empty.env" -f compose.yaml -f compose.prod.yaml config --format json
}

config=$(render "" 2> "$work/stderr") || { cat "$work/stderr" >&2; config=""; }
check "가짜 환경 변수로 config가 통과" "$([ -n "$config" ] && echo ok || echo fail)" ok
[ -n "$config" ] || { finish "compose.prod.yaml 시험"; }

q() { echo "$config" | jq -r "$1"; }

# 빠지면 안 되는 변수는 하나라도 없으면 config가 실패한다.
for name in POSTGRES_PASSWORD DJANGO_SECRET_KEY DJANGO_ALLOWED_HOSTS DJANGO_CSRF_TRUSTED_ORIGINS \
  KH_IMAGE_PREFIX KH_TAG KH_DB_TAG KH_EMBEDDING_BACKEND KH_GENERATION_BACKEND; do
  if render "$name" > /dev/null 2>&1; then result=passed; else result=failed; fi
  check "$name가 없으면 config 실패" "$result" failed
done

# 호스트 포트를 열지 않고 메모리 상한을 걸지 않는다.
check "호스트 포트 공개 없음" "$(q '[.services[] | select((.ports // []) | length > 0)] | length')" 0
check "mem_limit 없음" "$(q '[.services[] | select(has("mem_limit"))] | length')" 0
check "mem_reservation과 deploy 자원 제한 없음" "$(q '[.services[] | select(has("mem_reservation") or ((.deploy.resources.limits // {}) | length > 0))] | length')" 0
check "바인드 마운트 없음" "$(q '[.services[].volumes[]? | select(.type == "bind")] | length')" 0

# edge 네트워크: 외부 네트워크이고 backend와 frontend만 별칭으로 붙는다.
check "edge 네트워크는 외부 네트워크" "$(q '.networks.edge.external')" true
check "edge 네트워크 기본 이름(가안)" "$(q '.networks.edge.name')" portfolio-edge
check "KH_EDGE_NETWORK로 edge 이름을 바꿈" "$(render "" KH_EDGE_NETWORK=custom-edge | jq -r '.networks.edge.name')" custom-edge
check "backend의 edge 별칭" "$(q '.services.backend.networks.edge.aliases | join(",")')" kh-backend
check "frontend의 edge 별칭" "$(q '.services.frontend.networks.edge.aliases | join(",")')" kh-frontend
check "edge에 붙는 서비스는 backend와 frontend뿐" "$(q '[.services | to_entries[] | select(.value.networks | has("edge")) | .key] | sort | join(",")')" backend,frontend
check "db는 database 네트워크에만 붙음" "$(q '.services.db.networks | keys | join(",")')" database
check "worker는 edge에 붙지 않음" "$(q '.services.worker.networks | has("edge")')" false
check "app 네트워크의 기존 별칭 유지" "$(q '.services.backend.networks.app.aliases | join(",")')" kh-backend

# 이미지는 GHCR에서 받고 태그는 환경 변수다.
check "db 이미지" "$(q '.services.db.image')" ghcr.io/example/knowledgehub-db:4567ef01
check "backend 이미지" "$(q '.services.backend.image')" ghcr.io/example/knowledgehub-backend:0123abcd
check "frontend 이미지" "$(q '.services.frontend.image')" ghcr.io/example/knowledgehub-frontend:0123abcd
check "migrate와 worker는 backend와 같은 이미지" "$(q '[.services.migrate.image, .services.worker.image] | unique | join(",")')" ghcr.io/example/knowledgehub-backend:0123abcd
check "backend는 prod 단계로 빌드" "$(q '.services.backend.build.target')" prod

# 재시작 정책과 상태 확인. 한 번 실행하고 끝나는 migrate는 재시작하지 않는다.
for service in db backend worker frontend; do
  check "$service 재시작 정책" "$(q ".services.$service.restart")" unless-stopped
  check "$service 상태 확인 있음" "$(q ".services.$service | has(\"healthcheck\")")" true
done
check "migrate는 재시작 정책 없음" "$(q '.services.migrate.restart // "no"')" no

# 운영 값. DJANGO_DEBUG는 환경 변수가 1이어도 0이다.
for service in migrate backend worker; do
  check "$service DJANGO_DEBUG 꺼짐" "$(render "" DJANGO_DEBUG=1 | jq -r ".services.$service.environment.DJANGO_DEBUG")" 0
  check "$service 보안 쿠키 켜짐" "$(q ".services.$service.environment.DJANGO_SECURE_COOKIES")" 1
  check "$service KH_NUM_PROXIES 기본 1(edge 한 단)" "$(q ".services.$service.environment.KH_NUM_PROXIES")" 1
  check "$service 허용 호스트는 환경 변수 값" "$(q ".services.$service.environment.DJANGO_ALLOWED_HOSTS")" kh.example.test,kh-backend
done
check "KH_NUM_PROXIES를 바꿀 수 있음" "$(render "" KH_NUM_PROXIES=2 | jq -r '.services.backend.environment.KH_NUM_PROXIES')" 2

# 데이터 볼륨: PG 데이터와 원본 문서. 원본은 backend와 worker가 같은 볼륨을 쓴다.
check "db는 postgres-data 볼륨" "$(q '[.services.db.volumes[] | select(.type == "volume") | .source] | join(",")')" postgres-data
check "backend와 worker는 같은 원본 볼륨" "$(q '[.services.backend.volumes[].source, .services.worker.volumes[].source] | unique | join(",")')" originals-data

# backend 종료 유예는 gunicorn graceful-timeout(Dockerfile)보다 길어야 처리 중 요청이 끝난다.
graceful=$(sed -n 's/.*"--graceful-timeout", "\([0-9]*\)".*/\1/p' backend/Dockerfile)
# config는 250s를 4m10s로 풀어 쓴다. 분과 초를 초로 바꾼다.
grace=$(q '.services.backend.stop_grace_period')
grace_minutes=$(echo "$grace" | sed -n 's/^\([0-9]*\)m.*/\1/p')
grace_rest=$(echo "$grace" | sed 's/^[0-9]*m//; s/s$//')
grace_seconds=$(( ${grace_minutes:-0} * 60 + ${grace_rest:-0} ))
check "backend stop_grace_period가 graceful-timeout보다 김" "$([ "${grace_seconds:-0}" -gt "${graceful:-999999}" ] && echo yes || echo no)" yes

finish "compose.prod.yaml 시험"
