#!/usr/bin/env bash
# deploy/deploy.sh의 순서와 되돌리기를 가짜 docker, git, flock, smoke로 확인한다.
#   bash deploy/tests/test_deploy.sh
# 실제 컨테이너나 네트워크는 쓰지 않는다. 가짜 명령은 호출을 calls 파일에 적는다.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

setup() {
  rm -rf "$work/app" "$work/bin" "$work/state" "$work/stub"
  mkdir -p "$work/app/deploy" "$work/bin" "$work/state" "$work/stub"
  cp "$repo/deploy/deploy.sh" "$work/app/deploy/deploy.sh" 2>/dev/null || true
  cp "$repo/deploy/lib.sh" "$work/app/deploy/lib.sh" 2>/dev/null || true
  # 모두 가짜 값이다. 도메인은 예약 주소(example.test)다.
  printf 'KH_STATE_DIR=%s\nKH_HOST=kh.example.test\nKH_IMAGE_PREFIX=ghcr.io/example/knowledgehub\nDEMO_PASSWORD=fake-demo-password\n' "$work/state" > "$work/app/.env"
  : > "$work/stub/calls"
  # 정리 단계가 보는 이미지 목록. 현재 태그(aaa, bbb 등)와 db 트리 해시(dbtree1)가 아닌 것이 지워져야 한다.
  cat > "$work/stub/images" <<'LIST'
ghcr.io/example/knowledgehub-backend:old1
ghcr.io/example/knowledgehub-frontend:old1
ghcr.io/example/knowledgehub-db:dbtree0
ghcr.io/example/knowledgehub-db:dbtree1
LIST

  cat > "$work/app/deploy/smoke.sh" <<'STUB'
#!/usr/bin/env bash
sha=$(cat "$STUB/current")
pw=no; [ -n "${SMOKE_PASSWORD:-}" ] && pw=yes
echo "smoke $sha ${SMOKE_MODE:-full} $1 user=${SMOKE_USERNAME:-} pw=$pw" >> "$STUB/calls"
! grep -qx "$sha" "$STUB/smoke_fails" 2>/dev/null
STUB

  cat > "$work/bin/git" <<'STUB'
#!/usr/bin/env bash
case "$1" in
  fetch) ;;
  checkout)
    [ ! -f "$STUB/checkout_fails" ] || exit 1
    echo "${@: -1}" > "$STUB/current" ;;
  rev-parse) echo dbtree1 ;;
esac
STUB

  cat > "$work/bin/docker" <<'STUB'
#!/usr/bin/env bash
case "$1 $2" in
  "compose ps")
    # 실제 compose.prod.yaml처럼 태그 변수가 비어 있으면 실패한다. ps_fails 파일이 있으면 docker가 실패한 것처럼 0이 아닌 코드로 끝난다.
    echo "ps ${KH_TAG:-} ${KH_DB_TAG:-}" >> "$STUB/psenv"
    [ -n "${KH_TAG:-}" ] && [ -n "${KH_DB_TAG:-}" ] || exit 1
    [ ! -f "$STUB/ps_fails" ] || exit 1
    if [ -f "$STUB/db_running" ]; then echo db-container; fi ;;
  "compose exec")
    echo "dump for $(cat "$STUB/current" 2>/dev/null)"
    [ ! -f "$STUB/dump_fails" ] ;;
  "compose pull")
    echo "pull $KH_TAG $KH_DB_TAG" >> "$STUB/calls"
    ! grep -qx "$KH_TAG" "$STUB/pull_fails" 2>/dev/null ;;
  "compose up")
    echo "up $KH_TAG" >> "$STUB/calls"
    ! grep -qx "$KH_TAG" "$STUB/up_fails" 2>/dev/null ;;
  "network inspect") [ -f "$STUB/network_exists" ] ;;
  "network create")
    echo "network-create $3" >> "$STUB/calls"
    # network_create_race: ERP 배포가 먼저 만들어서 create는 이미 있다며 실패하고, 그 뒤 inspect는 성공한다.
    if [ -f "$STUB/network_create_race" ]; then
      echo "Error response from daemon: network with name $3 already exists" >&2
      touch "$STUB/network_exists"
      exit 1
    fi
    [ ! -f "$STUB/network_create_fails" ] ;;
  "image ls") cat "$STUB/images" ;;
  "image rm") echo "rm ${3#ghcr.io/example/knowledgehub-}" >> "$STUB/calls" ;;
esac
STUB
  # flock은 Windows의 Git Bash에 없다. 호출 인자만 locks 파일에 적고, flock_fails 파일이 있으면 시간 초과처럼 1로 끝난다.
  cat > "$work/bin/flock" <<'STUB'
#!/usr/bin/env bash
echo "flock $*" >> "$STUB/locks"
[ ! -f "$STUB/flock_fails" ]
STUB
  chmod +x "$work/bin/git" "$work/bin/docker" "$work/bin/flock"
  [ ! -f "$work/app/deploy/smoke.sh" ] || chmod +x "$work/app/deploy/smoke.sh"
}

deploy() {
  local code=0 sha=$1
  shift
  env "$@" STUB="$work/stub" PATH="$work/bin:$PATH" bash "$work/app/deploy/deploy.sh" "$sha" > "$work/output" 2>&1 || code=$?
  echo "$code"
}

calls() { tr '\n' ';' < "$work/stub/calls"; }
last_good() { cat "$work/state/LAST_GOOD" 2>/dev/null || echo none; }
output() { cat "$work/output"; }

host=https://kh.example.test

setup
check "첫 배포: 종료 코드" "$(deploy aaa)" 0
check "첫 배포: 네트워크 만들기 → 받기 → 기동 → smoke → 이미지 정리 순서" "$(calls)" "network-create portfolio-edge;pull aaa dbtree1;up aaa;smoke aaa full $host user= pw=yes;rm backend:old1;rm frontend:old1;rm db:dbtree0;"
check "첫 배포: LAST_GOOD 기록" "$(last_good)" aaa
check "첫 배포: 평범하게 만들면 이미 있다는 한 줄을 남기지 않음" "$(contains "$(output)" "이미 있다(다른 배포가 먼저 만들었다)")" no
check "첫 배포: 상태 디렉터리의 deploy.lock을 잠금" "$(cat "$work/stub/locks")" "flock -w 600 9"
check "첫 배포: 잠금 파일이 상태 디렉터리에 있음" "$(test -f "$work/state/deploy.lock" && echo yes || echo no)" yes
check "첫 배포: DB가 없으면 스냅샷 없음" "$(ls "$work/state/snapshots" 2>/dev/null | wc -l | tr -d ' ')" 0
check "첫 배포: 비밀번호 값을 출력하지 않음" "$(contains "$(output)" fake-demo-password)" no

touch "$work/stub/db_running" "$work/stub/network_exists"
: > "$work/stub/calls"
check "다음 배포: 종료 코드" "$(deploy bbb)" 0
check "다음 배포: 이미 있는 네트워크는 다시 만들지 않음" "$(contains "$(calls)" network-create)" no
check "다음 배포: LAST_GOOD 갱신" "$(last_good)" bbb
check "다음 배포: 배포 전 스냅샷 1개" "$(ls "$work/state/snapshots" | grep -c -- '-before-bbb.dump$')" 1
check "다음 배포: 스냅샷은 이전 커밋의 DB" "$(cat "$work/state/snapshots"/*-before-bbb.dump)" "dump for aaa"

echo ccc > "$work/stub/smoke_fails"
: > "$work/stub/calls"
check "smoke 실패: 0이 아닌 종료 코드" "$(deploy ccc)" 1
check "smoke 실패: LAST_GOOD으로 다시 기동" "$(calls)" "pull ccc dbtree1;up ccc;smoke ccc full $host user= pw=yes;pull bbb dbtree1;up bbb;smoke bbb full $host user= pw=yes;"
check "smoke 실패: LAST_GOOD 유지" "$(last_good)" bbb
check "smoke 실패: 코드도 LAST_GOOD으로" "$(cat "$work/stub/current")" bbb
check "smoke 실패: 이미지를 정리하지 않음" "$(contains "$(calls)" "rm ")" no

echo ddd > "$work/stub/pull_fails"
: > "$work/stub/calls"
check "이미지 받기 실패: 0이 아닌 종료 코드" "$(deploy ddd)" 1
check "이미지 받기 실패: 새 커밋을 기동하지 않고 되돌림" "$(calls)" "pull ddd dbtree1;pull bbb dbtree1;up bbb;smoke bbb full $host user= pw=yes;"
check "이미지 받기 실패: LAST_GOOD 유지" "$(last_good)" bbb

echo eee > "$work/stub/up_fails"
: > "$work/stub/calls"
check "기동 실패: 0이 아닌 종료 코드" "$(deploy eee)" 1
check "기동 실패: smoke 없이 LAST_GOOD으로 되돌림" "$(calls)" "pull eee dbtree1;up eee;pull bbb dbtree1;up bbb;smoke bbb full $host user= pw=yes;"
check "기동 실패: LAST_GOOD 유지" "$(last_good)" bbb

# 되돌리기도 실패하면 알리고 0이 아닌 코드로 끝난다.
echo bbb >> "$work/stub/smoke_fails"
: > "$work/stub/calls"
check "되돌리기 실패: 0이 아닌 종료 코드" "$(deploy ccc)" 1
check "되돌리기 실패: 직접 확인이 필요하다고 알림" "$(contains "$(output)" "되돌리기도 실패했다")" yes
sed -i '/^bbb$/d' "$work/stub/smoke_fails"

mkdir -p "$work/state/snapshots"
for n in 1 2 3 4 5 6; do touch -d "2026-01-0$n" "$work/state/snapshots/2026010${n}T000000Z-before-old$n.dump"; done
rm -f "$work/stub/pull_fails" "$work/stub/up_fails" "$work/stub/smoke_fails"
check "스냅샷 정리: 종료 코드" "$(deploy fff)" 0
check "스냅샷 정리: 기본은 최근 5개만 남김" "$(ls "$work/state/snapshots" | wc -l | tr -d ' ')" 5
mkdir -p "$work/state/snapshots"
for n in 1 2 3 4 5 6; do touch -d "2026-01-0$n" "$work/state/snapshots/2026010${n}T000000Z-before-old$n.dump"; done
check "스냅샷 보관 개수를 KH_SNAPSHOT_KEEP으로 바꿈" "$(deploy ggg KH_SNAPSHOT_KEEP=2)" 0
check "스냅샷 정리: KH_SNAPSHOT_KEEP=2면 2개" "$(ls "$work/state/snapshots" | wc -l | tr -d ' ')" 2

# 첫 배포(LAST_GOOD 없음)에서 실패하면 되돌릴 곳이 없다고 분명히 알린다.
setup
echo aaa > "$work/stub/smoke_fails"
check "첫 배포 실패: 0이 아닌 종료 코드" "$(deploy aaa)" 1
check "첫 배포 실패: 되돌릴 곳이 없어 다시 기동하지 않음" "$(calls)" "network-create portfolio-edge;pull aaa dbtree1;up aaa;smoke aaa full $host user= pw=yes;"
check "첫 배포 실패: LAST_GOOD 없음" "$(last_good)" none
check "첫 배포 실패: 되돌릴 LAST_GOOD이 없다고 알림" "$(contains "$(output)" "되돌릴 LAST_GOOD이 없다")" yes
check "첫 배포 실패: 첫 배포라고 알림" "$(contains "$(output)" "첫 배포다")" yes

# 첫 배포의 smoke는 기본 확인만 할 수 있다(시드 전이라 질의가 answered가 될 수 없다). 이 방식은 LAST_GOOD이 없을 때만 허용한다.
setup
check "첫 배포(기본 확인): 종료 코드" "$(deploy aaa KH_SMOKE_MODE=infra)" 0
check "첫 배포(기본 확인): smoke가 infra 방식으로 실행됨" "$(contains "$(calls)" "smoke aaa infra")" yes
check "첫 배포(기본 확인): LAST_GOOD 기록" "$(last_good)" aaa
: > "$work/stub/calls"
check "LAST_GOOD이 있으면 기본 확인만 하는 배포를 거부" "$(deploy bbb KH_SMOKE_MODE=infra)" 1
check "기본 확인 거부: 아무것도 하지 않음" "$(calls)" ""
check "기본 확인 거부: 이유를 알림" "$(contains "$(output)" "LAST_GOOD")" yes

setup
check "알 수 없는 KH_SMOKE_MODE는 거부" "$(deploy aaa KH_SMOKE_MODE=quick)" 1
check "알 수 없는 KH_SMOKE_MODE: 아무것도 하지 않음" "$(calls)" ""

# 스냅샷 실패: 배포를 시작하지 않는다.
setup
check "스냅샷 실패 준비: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/db_running" "$work/stub/dump_fails"
: > "$work/stub/calls"
check "스냅샷 실패: 0이 아닌 종료 코드" "$(deploy bbb)" 1
check "스냅샷 실패: 배포를 시작하지 않음" "$(calls)" ""
check "스냅샷 실패: 실패한 덤프 파일을 남기지 않음" "$(ls "$work/state/snapshots" | wc -l | tr -d ' ')" 0
check "스냅샷 실패: LAST_GOOD 유지" "$(last_good)" aaa

# 스냅샷 확인이 실패하면(docker compose ps가 0이 아닌 코드) DB가 없다고 보지 않고 배포를 시작하지 않는다.
setup
check "ps 실패 준비: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/db_running" "$work/stub/ps_fails"
: > "$work/stub/calls"
rm -f "$work/state/snapshots"/*.dump
check "ps 실패: 0이 아닌 종료 코드" "$(deploy bbb)" 1
check "ps 실패: 받기, 기동, smoke를 부르지 않음" "$(calls)" ""
check "ps 실패: LAST_GOOD 유지" "$(last_good)" aaa
check "ps 실패: DB 상태를 확인하지 못했다고 알림" "$(contains "$(output)" "DB 상태를 확인하지 못했다")" yes
rm -f "$work/stub/ps_fails"

# ps에도 태그 변수를 채워 부른다(필수 변수 처리에 기대지 않는다).
setup
rm -f "$work/stub/psenv"
check "ps 태그 준비: 첫 배포" "$(deploy aaa)" 0
check "ps에 KH_TAG, KH_DB_TAG를 채워 부름" "$(sort -u "$work/stub/psenv")" "ps snapshot snapshot"

# LAST_GOOD이 있는데 DB가 실행 중이 아니면 스냅샷 없이 마이그레이션하지 않는다. 첫 배포(LAST_GOOD 없음)만 건너뛴다.
setup
check "DB 없음 준비: 첫 배포" "$(deploy aaa)" 0
rm -f "$work/stub/db_running"
: > "$work/stub/calls"
check "LAST_GOOD이 있고 DB가 꺼져 있으면: 0이 아닌 종료 코드" "$(deploy bbb)" 1
check "LAST_GOOD이 있고 DB가 꺼져 있으면: 아무것도 하지 않음" "$(calls)" ""
check "LAST_GOOD이 있고 DB가 꺼져 있으면: LAST_GOOD 유지" "$(last_good)" aaa
check "LAST_GOOD이 있고 DB가 꺼져 있으면: 스냅샷 없이 마이그레이션하지 않는다고 알림" "$(contains "$(output)" "스냅샷 없이 마이그레이션하지 않는다")" yes
check "LAST_GOOD이 있고 DB가 꺼져 있으면: DB를 올린 뒤 다시 배포하라고 알림" "$(contains "$(output)" "DB를 올린 뒤 다시 배포")" yes

# release 전에 실패하면 작업 트리를 LAST_GOOD으로 되돌린다(워크플로가 잠금 전에 새 커밋을 checkout해 둔다).
setup
check "작업 트리 준비: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/db_running" "$work/stub/dump_fails"
echo bbb > "$work/stub/current"
check "스냅샷 실패: 종료 코드" "$(deploy bbb)" 1
check "스냅샷 실패: 작업 트리를 LAST_GOOD으로 되돌림" "$(cat "$work/stub/current")" aaa
rm -f "$work/stub/dump_fails"

setup
check "작업 트리 준비2: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/flock_fails"
echo bbb > "$work/stub/current"
check "잠금 시간 초과(LAST_GOOD 있음): 종료 코드" "$(deploy bbb)" 1
check "잠금 시간 초과(LAST_GOOD 있음): 작업 트리를 LAST_GOOD으로 되돌림" "$(cat "$work/stub/current")" aaa
rm -f "$work/stub/flock_fails"

setup
check "작업 트리 준비3: 첫 배포" "$(deploy aaa)" 0
echo bbb > "$work/stub/current"
check "기본 확인 거부(LAST_GOOD 있음): 종료 코드" "$(deploy bbb KH_SMOKE_MODE=infra)" 1
check "기본 확인 거부: 작업 트리를 LAST_GOOD으로 되돌림" "$(cat "$work/stub/current")" aaa
echo bbb > "$work/stub/current"
sed -i '/^KH_HOST=/d' "$work/app/.env"
check "KH_HOST 누락(LAST_GOOD 있음): 종료 코드" "$(deploy bbb)" 1
check "KH_HOST 누락: 작업 트리를 LAST_GOOD으로 되돌림" "$(cat "$work/stub/current")" aaa

# 되돌리기가 실패해도 원래 실패를 가리지 않는다(경고만).
setup
check "되돌리기 실패 준비: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/db_running" "$work/stub/dump_fails" "$work/stub/checkout_fails"
check "작업 트리 되돌리기 실패: 원래 종료 코드 1" "$(deploy bbb)" 1
check "작업 트리 되돌리기 실패: 경고를 남김" "$(contains "$(output)" "작업 트리를 되돌리지 못했다")" yes
check "작업 트리 되돌리기 실패: 원래 실패 이유도 남아 있음" "$(contains "$(output)" "DB 스냅샷에 실패했다")" yes

# 첫 배포(LAST_GOOD 없음)의 이른 실패는 되돌릴 곳이 없어 작업 트리를 건드리지 않는다.
setup
touch "$work/stub/flock_fails"
echo aaa > "$work/stub/current"
check "첫 배포 잠금 시간 초과: 종료 코드" "$(deploy aaa)" 1
check "첫 배포 잠금 시간 초과: 작업 트리를 건드리지 않음" "$(cat "$work/stub/current")" aaa

# run_deploy와 그 안의 함수에서도 set -e가 살아 있다: 문장 하나가 실패하면 그 자리에서 멈추고 0이 아닌 코드로 끝난다.
setup
check "네트워크 실패 준비: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/db_running" "$work/stub/network_create_fails"
rm -f "$work/stub/network_exists"
: > "$work/stub/calls"
echo bbb > "$work/stub/current"
check "네트워크 만들기 실패: 0이 아닌 종료 코드" "$(deploy bbb)" 1
check "네트워크 만들기 실패: 받기, 기동, smoke를 부르지 않음" "$(calls)" "network-create portfolio-edge;"
check "네트워크 만들기 실패: LAST_GOOD 유지" "$(last_good)" aaa
check "네트워크 만들기 실패: 배포 완료라고 하지 않음" "$(contains "$(output)" "배포 완료")" no
check "네트워크 만들기 실패: 이미 있다는 한 줄을 남기지 않음" "$(contains "$(output)" "이미 있다(다른 배포가 먼저 만들었다)")" no
check "네트워크 만들기 실패: 작업 트리를 LAST_GOOD으로 되돌림" "$(cat "$work/stub/current")" aaa

# ERP 배포와 겹쳐 create가 "already exists"로 실패해도 그 뒤 inspect가 성공하면 배포를 이어 간다.
setup
check "네트워크 경합 준비: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/db_running" "$work/stub/network_create_race"
rm -f "$work/stub/network_exists"
: > "$work/stub/calls"
check "네트워크 만들기 경합: 종료 코드" "$(deploy bbb)" 0
check "네트워크 만들기 경합: 만들기 시도 뒤 받기, 기동, smoke까지 감" "$(calls)" "network-create portfolio-edge;pull bbb dbtree1;up bbb;smoke bbb full $host user= pw=yes;rm backend:old1;rm frontend:old1;rm db:dbtree0;"
check "네트워크 만들기 경합: LAST_GOOD 갱신" "$(last_good)" bbb
check "네트워크 만들기 경합: 이미 있어서 계속한다는 한 줄을 남김" "$(contains "$(output)" "edge 네트워크 portfolio-edge가 이미 있다(다른 배포가 먼저 만들었다). 계속한다.")" yes

# 스냅샷 파일 이름 바꾸기(mv)가 실패하면 .dump 없이 배포를 진행하지 않는다. 스냅샷 디렉터리를 쓸 수 없게 만들어 흉내 낸다.
setup
check "mv 실패 준비: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/db_running"
mkdir -p "$work/state/snapshots"
# 이전 스냅샷이 하나 있어야 마지막 ls가 성공해, mv 실패가 뒤 문장의 실패에 가려지지 않는다.
touch "$work/state/snapshots/20260101T000000Z-before-old.dump"
cat > "$work/bin/mv" <<'STUB'
#!/usr/bin/env bash
exit 1
STUB
chmod +x "$work/bin/mv"
: > "$work/stub/calls"
check "스냅샷 이름 바꾸기 실패: 0이 아닌 종료 코드" "$(deploy bbb)" 1
check "스냅샷 이름 바꾸기 실패: 받기, 기동, smoke를 부르지 않음" "$(calls)" ""
check "스냅샷 이름 바꾸기 실패: LAST_GOOD 유지" "$(last_good)" aaa
rm -f "$work/bin/mv"

# LAST_GOOD을 쓰지 못하면 배포 완료가 아니다. LAST_GOOD 자리를 디렉터리로 만들어 쓰기 실패를 흉내 낸다.
setup
mkdir "$work/state/LAST_GOOD"
check "LAST_GOOD 쓰기 실패: 0이 아닌 종료 코드" "$(deploy aaa)" 1
check "LAST_GOOD 쓰기 실패: 배포 완료라고 하지 않음" "$(contains "$(output)" "배포 완료")" no

# 실패한 커밋이 LAST_GOOD과 같을 때와 LAST_GOOD이 없을 때의 문구를 나눈다.
setup
check "같은 커밋 준비: 첫 배포" "$(deploy aaa)" 0
touch "$work/stub/db_running"
echo aaa > "$work/stub/smoke_fails"
check "LAST_GOOD과 같은 커밋 실패: 종료 코드" "$(deploy aaa)" 1
check "LAST_GOOD과 같은 커밋 실패: 첫 배포라고 하지 않음" "$(contains "$(output)" "첫 배포다")" no
check "LAST_GOOD과 같은 커밋 실패: 같은 커밋이라고 알림" "$(contains "$(output)" "LAST_GOOD과 같은 커밋")" yes

setup
touch "$work/stub/flock_fails"
check "잠금 시간 초과: 0이 아닌 종료 코드" "$(deploy aaa)" 1
check "잠금 시간 초과: 아무것도 하지 않음" "$(calls)" ""
check "잠금 시간 초과: LAST_GOOD 없음" "$(last_good)" none

# 설정 오류는 시작하지 않는다.
setup
sed -i '/^KH_HOST=/d' "$work/app/.env"
check "KH_HOST가 없으면 거부" "$(deploy aaa)" 1
check "KH_HOST가 없으면 아무것도 하지 않음" "$(calls)" ""

# 환경 변수가 .env보다 먼저다. KH_EDGE_NETWORK와 SMOKE_BASE_URL을 바꿀 수 있다.
setup
check "KH_EDGE_NETWORK와 SMOKE_BASE_URL을 환경 변수로 바꿈" "$(deploy aaa KH_EDGE_NETWORK=other-edge SMOKE_BASE_URL=http://127.0.0.1:3300)" 0
check "바꾼 네트워크 이름과 기준 주소를 씀" "$(calls)" "network-create other-edge;pull aaa dbtree1;up aaa;smoke aaa full http://127.0.0.1:3300 user= pw=yes;rm backend:old1;rm frontend:old1;rm db:dbtree0;"

setup
check "smoke 계정 이름을 KH_SMOKE_USERNAME으로 바꿈" "$(deploy aaa KH_SMOKE_USERNAME=member-purchasing)" 0
check "smoke에 계정 이름이 전달됨" "$(contains "$(calls)" "user=member-purchasing")" yes

finish "deploy.sh 시험"
