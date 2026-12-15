#!/usr/bin/env bash
# deploy/cleanup-daily.sh와 deploy/first-seed.sh의 순서와 안전장치를 가짜 docker, git, flock, smoke로 확인한다.
#   bash deploy/tests/test_ops_scripts.sh
# 실제 컨테이너나 외부 호출(Voyage)을 쓰지 않는다.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

setup() {
  rm -rf "$work/app" "$work/bin" "$work/state" "$work/stub"
  mkdir -p "$work/app/deploy" "$work/bin" "$work/state" "$work/stub"
  for script in cleanup-daily.sh first-seed.sh lib.sh; do cp "$repo/deploy/$script" "$work/app/deploy/$script" 2>/dev/null || true; done
  printf 'KH_STATE_DIR=%s\nKH_HOST=kh.example.test\nDEMO_PASSWORD=fake-demo-password\n' "$work/state" > "$work/app/.env"
  echo aaa > "$work/state/LAST_GOOD"
  : > "$work/stub/calls"
  cat > "$work/app/deploy/smoke.sh" <<'STUB'
#!/usr/bin/env bash
echo "smoke ${SMOKE_MODE:-full} $1 pw=$([ -n "${SMOKE_PASSWORD:-}" ] && echo yes || echo no)" >> "$STUB/calls"
[ ! -f "$STUB/smoke_fails" ]
STUB
  cat > "$work/bin/git" <<'STUB'
#!/usr/bin/env bash
case "$1" in rev-parse) echo dbtree1 ;; esac
STUB
  cat > "$work/bin/docker" <<'STUB'
#!/usr/bin/env bash
if [ "$1 $2" = "compose exec" ]; then
  # docker compose exec -T backend python manage.py <명령> ...
  echo "$7 tag=$KH_TAG" >> "$STUB/calls"
  ! grep -qx "$7" "$STUB/fails" 2>/dev/null
fi
STUB
  cat > "$work/bin/flock" <<'STUB'
#!/usr/bin/env bash
echo "flock $*" >> "$STUB/locks"
[ ! -f "$STUB/flock_fails" ]
STUB
  chmod +x "$work/bin/git" "$work/bin/docker" "$work/bin/flock" "$work/app/deploy/smoke.sh"
}

run() {
  local script=$1 code=0
  shift
  env STUB="$work/stub" PATH="$work/bin:$PATH" bash "$work/app/deploy/$script" "$@" > "$work/output" 2>&1 || code=$?
  echo "$code"
}
calls() { tr '\n' ';' < "$work/stub/calls"; }
output() { cat "$work/output"; }

# --- cleanup-daily.sh
setup
check "정리: 종료 코드" "$(run cleanup-daily.sh)" 0
check "정리: 마지막 배포의 태그로 cleanup_daily를 실행" "$(calls)" "cleanup_daily tag=aaa;"
check "정리: deploy.lock을 잠금" "$(cat "$work/stub/locks")" "flock -w 600 9"

setup
echo cleanup_daily > "$work/stub/fails"
check "정리 실패(단계 실패 포함): 0이 아닌 종료 코드" "$(run cleanup-daily.sh)" 1
check "정리 실패: 실패를 알림" "$(contains "$(output)" "정리 실패")" yes

setup
rm "$work/state/LAST_GOOD"
check "정리: 배포한 적이 없으면 거부" "$(run cleanup-daily.sh)" 1
check "정리: 배포한 적이 없으면 아무것도 하지 않음" "$(calls)" ""

setup
touch "$work/stub/flock_fails"
check "정리: 잠금 시간 초과면 실패" "$(run cleanup-daily.sh)" 1
check "정리: 잠금 시간 초과면 아무것도 하지 않음" "$(calls)" ""

# --- first-seed.sh: 실제 Voyage 호출이 생기는 단계라 확인 없이는 실행하지 않는다.
setup
check "시드: --yes 없이는 거부" "$(run first-seed.sh)" 1
check "시드: 거부하면 아무것도 하지 않음" "$(calls)" ""
check "시드: 실제 Voyage 호출이 생긴다고 알림" "$(contains "$(output)" "Voyage")" yes

setup
check "시드: --yes면 종료 코드 0" "$(run first-seed.sh --yes)" 0
check "시드: seed_demo → seed_questions → seed_corpus → 질의 스모크 순서" "$(calls)" "seed_demo tag=aaa;seed_questions tag=aaa;seed_corpus tag=aaa;smoke full https://kh.example.test pw=yes;"
check "시드: 비밀번호를 출력하지 않음" "$(contains "$(output)" fake-demo-password)" no

setup
echo seed_corpus > "$work/stub/fails"
check "시드: seed_corpus 실패면 실패하고 스모크를 하지 않음" "$(run first-seed.sh --yes)" 1
check "시드: 실패 뒤 스모크 없음" "$(contains "$(calls)" smoke)" no

setup
touch "$work/stub/smoke_fails"
check "시드: 질의 스모크가 실패하면 실패" "$(run first-seed.sh --yes)" 1

setup
sed -i '/^DEMO_PASSWORD=/d' "$work/app/.env"
check "시드: DEMO_PASSWORD가 없으면 거부" "$(run first-seed.sh --yes)" 1
check "시드: DEMO_PASSWORD가 없으면 아무것도 하지 않음" "$(calls)" ""

finish "운영 보조 스크립트 시험"
