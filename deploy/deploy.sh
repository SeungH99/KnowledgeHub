#!/usr/bin/env bash
# 서버에서 한 커밋을 배포한다. GitHub Actions가 SSM으로 실행한다(.github/workflows/deploy.yml).
#   deploy/deploy.sh <커밋 SHA>
# 순서: 잠금 → 배포 전 DB 스냅샷 → 외부 edge 네트워크 확인·생성 → 코드와 이미지 받기 → migrate와 기동 → smoke → LAST_GOOD 기록 → 쓰지 않는 이전 이미지 정리.
# migrate는 compose가 backend와 worker보다 먼저 한 번 실행하는 서비스다(depends_on). 따로 부르지 않고 up 안에서 돈다.
# 이미지 받기, 기동, smoke 중 하나라도 실패하면 LAST_GOOD 커밋의 코드와 이미지로 다시 올리고 0이 아닌 코드로 끝난다.
# DB는 되돌리지 않는다. 그래서 마이그레이션은 직전 배포의 코드와 호환돼야 한다(deploy/README.md).
# 설정은 환경 변수 또는 저장소 디렉터리의 .env에서 읽는다(deploy/lib.sh의 setting, deploy/README.md의 표).
#   KH_SMOKE_MODE=infra  첫 배포에서만 쓴다. 시드 전이라 질의 스모크를 할 수 없으므로 기본 확인만 한다.
set -euo pipefail

# 스크립트 전체를 함수로 감싼다. 실행 중에 git checkout이 이 파일을 바꿔도 이미 읽은 내용으로 끝까지 간다.
# run_deploy와 그 안의 함수는 평범하게 부른다(|| 나 if 조건 안에서 부르지 않는다). 그래야 set -e가 살아 있어 문장 하나가 실패하면 그 자리에서 멈춘다.
# 워크플로가 잠금보다 먼저 새 커밋을 checkout해 두므로, release 전에 실패하면 EXIT 트랩이 작업 트리를 LAST_GOOD으로 되돌린다.
# 되돌리지 않으면 컨테이너는 LAST_GOOD 이미지인데 정기 백업, 정리, 점검이 새 커밋의 스크립트와 compose 파일을 쓰게 된다.
released=0
rollback_sha=""

# EXIT 트랩: 종료 코드가 0이 아니고 release 전이고 LAST_GOOD이 있으면 작업 트리를 되돌린다. 원래 종료 코드를 그대로 지키고 되돌리기 실패는 경고만 한다.
restore_worktree() {
  local code=$?
  if [ "$code" -ne 0 ] && [ "$released" -eq 0 ] && [ -n "$rollback_sha" ]; then
    echo "배포를 시작하지 못했다. 작업 트리를 LAST_GOOD($rollback_sha)으로 되돌린다." >&2
    git checkout --quiet --detach "$rollback_sha" ||
      echo "경고: 작업 트리를 되돌리지 못했다. 서버의 저장소가 배포하지 않은 커밋일 수 있다. 직접 확인이 필요하다." >&2
  fi
  exit "$code"
}

main() {
  local sha=${1:?사용법: deploy/deploy.sh <커밋 SHA>}
  local app_dir
  app_dir=$(cd "$(dirname "$0")/.." && pwd)
  cd "$app_dir"
  # shellcheck source=deploy/lib.sh
  . deploy/lib.sh

  local state last_good=""
  state=$(state_dir)
  if [ -f "$state/LAST_GOOD" ]; then last_good=$(cat "$state/LAST_GOOD"); fi
  rollback_sha=$last_good
  trap restore_worktree EXIT

  run_deploy "$sha" "$state" "$last_good"
}

run_deploy() {
  local sha=$1 state=$2 last_good=$3

  local host base_url mode keep
  host=$(setting KH_HOST)
  [ -n "$host" ] || { echo ".env에 KH_HOST를 설정하세요(공개 호스트 이름)." >&2; return 1; }
  base_url=$(setting SMOKE_BASE_URL)
  base_url=${base_url:-https://$host}
  mode=$(setting KH_SMOKE_MODE)
  mode=${mode:-full}
  keep=$(setting KH_SNAPSHOT_KEEP)
  keep=${keep:-5}
  case "$mode" in
    full | infra) ;;
    *) echo "KH_SMOKE_MODE는 full 또는 infra여야 한다: $mode" >&2; return 1 ;;
  esac

  # 상태 디렉터리의 deploy.lock을 쥐고 끝까지 간다(프로세스가 끝나면 풀린다). 백업과 정기 정리도 같은 파일을 flock으로 잠가서
  # 배포 중에는 그 작업이 기다리고 그 작업 중에는 배포가 기다린다.
  mkdir -p "$state"
  exec 9> "$state/deploy.lock"
  flock -w 600 9 || { echo "다른 작업(백업, 정리 등)이 deploy.lock을 10분 넘게 쥐고 있다. 배포를 시작하지 않는다." >&2; return 1; }

  local last_good_file=$state/LAST_GOOD
  if [ "$mode" = infra ] && [ -n "$last_good" ]; then
    echo "LAST_GOOD이 있는 서버에서는 KH_SMOKE_MODE=infra를 쓸 수 없다. 질의 스모크를 건너뛰는 배포는 첫 배포에만 허용한다." >&2
    return 1
  fi

  snapshot "$sha" "$state" "$keep" "$last_good"
  ensure_edge_network

  released=1
  if release "$sha" && run_smoke "$base_url" "$mode"; then
    echo "$sha" > "$last_good_file"
    echo "배포 완료: $sha"
    # 실행 중이거나 방금 배포한 것이 아닌 KH 이미지를 지운다. 디스크가 DB와 같은 볼륨이다. 같은 서버의 다른 서비스(ERP) 이미지는 지우지 않는다.
    # 되돌릴 때는 이미지를 GHCR에서 다시 받는다. 정리가 실패해도 배포는 성공이다.
    prune_images || echo "이전 이미지 정리에 실패했다." >&2
    return 0
  fi

  echo "배포 실패: $sha" >&2
  if [ -z "$last_good" ]; then
    echo "되돌릴 LAST_GOOD이 없다(첫 배포다). 되돌리지 않고 스택을 그대로 둔다. 로그를 확인한 뒤 다시 배포한다." >&2
    return 1
  fi
  if [ "$last_good" = "$sha" ]; then
    echo "실패한 커밋이 LAST_GOOD과 같은 커밋이라 되돌릴 다른 커밋이 없다. 스택을 그대로 둔다. 로그를 확인한 뒤 다시 배포한다." >&2
    return 1
  fi
  echo "LAST_GOOD으로 되돌린다: $last_good" >&2
  if release "$last_good" && run_smoke "$base_url" full; then
    echo "되돌리기 완료: $last_good" >&2
  else
    echo "되돌리기도 실패했다. 직접 확인이 필요하다." >&2
  fi
  return 1
}

# 배포 전 DB 스냅샷. 최근 N개(기본 5)만 남긴다.
# - DB 상태를 확인하지 못하면(docker compose ps 실패) 배포를 시작하지 않는다. 출력이 비었다는 이유만으로 DB가 없다고 보지 않는다.
# - DB가 실행 중이 아니고 LAST_GOOD이 있으면 시작하지 않는다. 스냅샷 없이 마이그레이션이 돌면 안 된다.
# - DB가 실행 중이 아니고 LAST_GOOD도 없으면(첫 배포) 스냅샷을 건너뛴다.
snapshot() {
  local sha=$1 state=$2 keep=$3 last_good=$4
  # compose.prod.yaml이 태그 변수를 요구하므로 ps와 exec에도 값을 채운다. 이 명령들은 실행 중인 컨테이너를 볼 뿐이라 태그는 이미지에 영향을 주지 않는다.
  local running
  if ! running=$(KH_TAG=snapshot KH_DB_TAG=snapshot docker compose ps --quiet --status running db); then
    echo "DB 상태를 확인하지 못했다(docker compose ps 실패). 스냅샷을 만들 수 없으므로 배포를 시작하지 않는다." >&2
    return 1
  fi
  if [ -z "$running" ]; then
    if [ -n "$last_good" ]; then
      echo "DB가 실행 중이 아니다. 스냅샷 없이 마이그레이션하지 않는다. DB를 올린 뒤 다시 배포한다(deploy/README.md)." >&2
      return 1
    fi
    echo "DB가 실행 중이 아니다(첫 배포). 스냅샷을 건너뛴다."
    return 0
  fi
  mkdir -p "$state/snapshots"
  local file
  file=$state/snapshots/$(date -u +%Y%m%dT%H%M%SZ)-before-$sha.dump
  # 임시 이름으로 받고 성공했을 때만 이름을 바꾼다. 실패한 덤프가 스냅샷 자리를 차지하지 않는다.
  if ! KH_TAG=snapshot KH_DB_TAG=snapshot docker compose exec -T db sh -c 'pg_dump --format=custom -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$file.partial"; then
    rm -f "$file.partial"
    echo "DB 스냅샷에 실패했다. 배포를 시작하지 않는다." >&2
    return 1
  fi
  mv "$file.partial" "$file"
  echo "DB 스냅샷: $file"
  # shellcheck disable=SC2012
  ls -1t "$state/snapshots"/*.dump | tail -n +$((keep + 1)) | xargs -r rm --
}

# 앞단 Nginx(ERP edge)와 이어지는 외부 Docker 네트워크가 없으면 만든다. 있으면 그대로 둔다. 앞단이 없어도 KH 스택은 뜬다.
# ERP 배포와 동시에 돌면 한쪽의 create가 "already exists"로 실패한다. create가 실패해도 그 뒤 inspect가 성공하면 성공이다.
# 둘 다 실패하면 0이 아닌 코드로 돌려주고, run_deploy가 평범하게 부르므로 set -e가 그 자리에서 멈춘다.
ensure_edge_network() {
  local name
  name=$(edge_network)
  docker network inspect "$name" > /dev/null 2>&1 && return 0
  docker network create "$name" > /dev/null && return 0
  docker network inspect "$name" > /dev/null 2>&1 || return 1
  echo "edge 네트워크 ${name}가 이미 있다(다른 배포가 먼저 만들었다). 계속한다."
}

# 한 커밋의 코드와 이미지로 스택을 올린다. migrate 서비스가 backend와 worker보다 먼저 실행된다.
release() {
  local sha=$1
  # if 조건 안에서 불린 함수는 set -e가 적용되지 않는다. 한 단계가 실패하면 멈추도록 &&로 잇는다.
  git fetch --quiet origin &&
    git checkout --quiet --detach "$sha" &&
    use_release "$sha" &&
    docker compose pull --quiet db backend frontend &&
    docker compose up --detach --no-build --wait --wait-timeout 180
}

# 바깥에서 배포된 스택을 확인한다. 비밀번호는 환경 변수로만 넘기고 출력하지 않는다.
run_smoke() {
  local base_url=$1 mode=$2
  SMOKE_MODE=$mode \
    SMOKE_USERNAME=$(setting KH_SMOKE_USERNAME) \
    SMOKE_PASSWORD=$(setting DEMO_PASSWORD) \
    SMOKE_ERP_URL=$(setting KH_SMOKE_ERP_URL) \
    deploy/smoke.sh "$base_url"
}

# KH 이미지 중 방금 올린 태그(KH_TAG, KH_DB_TAG)가 아닌 것을 지운다. 컨테이너가 쓰는 이미지는 docker가 지우지 않는다.
prune_images() {
  local prefix ref
  prefix=$(setting KH_IMAGE_PREFIX)
  [ -n "$prefix" ] || return 0
  docker image ls --format '{{.Repository}}:{{.Tag}}' --filter "reference=$prefix-*" | while read -r ref; do
    case "$ref" in
      *":$KH_TAG" | *":$KH_DB_TAG") ;;
      *) docker image rm "$ref" > /dev/null 2>&1 || true ;;
    esac
  done
}

main "$@"
