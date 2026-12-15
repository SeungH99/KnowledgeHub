#!/usr/bin/env bash
# deploy/smoke.sh를 가짜 KH 서버(deploy/tests/fake_kh_server.py)로 확인한다.
#   bash deploy/tests/test_smoke.sh
# 통과 경로와 실패 경로(틀린 주소, 로그인 실패, answered가 아닌 결과, 확장 누락, 다른 서비스의 응답 등)를 본다.
# 실제 서버, Voyage, Anthropic을 쓰지 않는다. 필요한 것: python3(또는 py -3), curl.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
work=$(mktemp -d)
pids=()
cleanup() {
  local pid
  for pid in "${pids[@]:-}"; do [ -z "$pid" ] || kill "$pid" 2> /dev/null || true; done
  rm -rf "$work"
}
trap cleanup EXIT

if command -v python3 > /dev/null 2>&1 && python3 -c 'import sys' > /dev/null 2>&1; then py=(python3); else py=(py -3); fi

n=0
# 가짜 서버를 띄우고 기준 주소를 base에 둔다: serve <방식>
serve() {
  n=$((n + 1))
  rm -f "$work/port$n"
  "${py[@]}" "$repo/deploy/tests/fake_kh_server.py" "$work/port$n" "$1" &
  pids+=("$!")
  local i
  for i in $(seq 1 50); do
    [ -s "$work/port$n" ] && break
    sleep 0.1
  done
  base=http://127.0.0.1:$(cat "$work/port$n")
  log=$work/port$n.log
}

# smoke를 실행하고 종료 코드를 돌려준다. 출력은 $work/out에 둔다: run_smoke <기준 주소> [NAME=값...]
run_smoke() {
  local url=$1 code=0
  shift
  env SMOKE_PASSWORD=fake-demo-password "$@" bash "$repo/deploy/smoke.sh" "$url" > "$work/out" 2>&1 || code=$?
  echo "$code"
}
out() { cat "$work/out"; }

serve ok
ok_base=$base
ok_log=$log
check "통과 경로: 종료 코드" "$(run_smoke "$ok_base")" 0
check "통과 경로: ready 확장 3개 확인을 알림" "$(contains "$(out)" "확장")" yes
check "통과 경로: 질의가 answered임을 알림" "$(contains "$(out)" "answered")" yes
check "통과 경로: 마지막 줄이 smoke 통과" "$(contains "$(out | tail -n 1)" "smoke 통과: $ok_base")" yes
check "통과 경로: 로그인 요청에 Origin과 CSRF 토큰을 보냄" "$(grep -c "POST /api/v1/auth/login/ origin=$ok_base csrf=fake-csrf" "$ok_log")" 1
check "통과 경로: 첫 시드 질문을 질의함(질의 POST 1건)" "$(grep -c 'POST /api/v1/organizations/org-fake-1/queries/' "$ok_log")" 1
check "통과 경로: 인용 청크와 원본 파일을 열어 봄" "$(grep -c 'GET /api/v1/organizations/org-fake-1/chunks/chunk-1/\|GET /api/v1/organizations/org-fake-1/documents/doc-1/versions/ver-1/file/' "$ok_log")" 2
check "통과 경로: 비밀번호를 출력하지 않음" "$(contains "$(out)" fake-demo-password)" no
check "통과 경로: SMOKE_ERP_URL이 없으면 건너뛴다고 출력" "$(contains "$(out)" "건너뜀")" yes

# 계정 이름은 SMOKE_USERNAME으로 바꾼다(기본 admin-all). 가짜 서버는 이름을 가리지 않는다.
check "SMOKE_USERNAME을 줘도 통과" "$(run_smoke "$ok_base" SMOKE_USERNAME=member-purchasing)" 0

# 기본 확인(infra)은 로그인과 질의를 하지 않는다.
serve ok
: > "$log"
check "infra 방식: 비밀번호 없이 통과" "$(env -u SMOKE_PASSWORD SMOKE_MODE=infra bash "$repo/deploy/smoke.sh" "$base" > "$work/out" 2>&1 && echo 0 || echo 1)" 0
check "infra 방식: 로그인과 질의 요청 없음" "$(grep -c 'POST' "$log" || true)" 0
check "infra 방식: 질의를 건너뛴다고 출력" "$(contains "$(out)" "infra")" yes
check "알 수 없는 SMOKE_MODE는 실패" "$(run_smoke "$ok_base" SMOKE_MODE=quick)" 1

# ERP 호스트 확인: 값이 주어졌을 때만 한다. ERP 주소가 KH의 응답(extensions)을 내면 실패한다.
serve not_kh
erp_base=$base
check "ERP 주소가 KH 응답이 아니면 통과" "$(run_smoke "$ok_base" SMOKE_ERP_URL="$erp_base")" 0
check "ERP 확인을 했다고 출력" "$(contains "$(out)" "ERP")" yes
check "ERP 주소가 KH 응답이면 실패" "$(run_smoke "$ok_base" SMOKE_ERP_URL="$ok_base")" 1
check "KH 주소가 KH 응답이 아니면 실패(다른 서비스가 대신 응답)" "$(run_smoke "$erp_base")" 1
# ERP 호스트에 연결하지 못하면 판단할 수 없다. KH가 정상이면 경고만 남기고 통과한다. 출력에 ERP 주소와 curl의 오류 글을 넣지 않는다(공개 로그).
erp_marker=erp-marker-path
check "ERP 주소에 연결할 수 없으면 통과(경고만)" "$(run_smoke "$ok_base" SMOKE_ERP_URL=http://127.0.0.1:9/$erp_marker)" 0
check "ERP 연결 실패: 경고를 남김" "$(contains "$(out)" "경고")" yes
check "ERP 연결 실패: curl 종료 코드를 알림" "$(contains "$(out)" "curl 종료 코드")" yes
check "ERP 연결 실패: 출력에 ERP 주소가 없음" "$(contains "$(out)" "$erp_marker")" no
check "ERP 연결 실패: 뒤 단계(로그인, 질의)까지 감" "$(contains "$(out)" "시드 질의가 answered")" yes
run_smoke "$ok_base" SMOKE_ERP_URL="$ok_base" > /dev/null
check "ERP 주소가 KH 응답이면: 실패 줄에 ERP 주소가 없음" "$(contains "$(grep 'smoke 실패' "$work/out")" "$ok_base")" no

# 실패 경로
check "틀린 주소: 0이 아닌 종료 코드" "$(run_smoke http://127.0.0.1:9)" 1
check "틀린 주소: 실패 이유를 알림" "$(contains "$(out)" "smoke 실패")" yes
check "주소 인자가 없으면 실패" "$(env SMOKE_PASSWORD=x bash "$repo/deploy/smoke.sh" > "$work/out" 2>&1 && echo 0 || echo 1)" 1

serve ext_missing
check "확장 누락(ready 503): 0이 아닌 종료 코드" "$(run_smoke "$base")" 1
check "확장 누락: 빠진 확장 이름을 알림" "$(contains "$(out)" pg_bigm)" yes

serve login_fail
check "로그인 실패: 0이 아닌 종료 코드" "$(run_smoke "$base")" 1
check "로그인 실패: 로그인이라고 알림" "$(contains "$(out)" "로그인")" yes

check "비밀번호가 틀리면 실패" "$(run_smoke "$ok_base" SMOKE_PASSWORD=wrong-password)" 1
check "full 방식에 비밀번호가 없으면 실패" "$(env -u SMOKE_PASSWORD bash "$repo/deploy/smoke.sh" "$ok_base" > "$work/out" 2>&1 && echo 0 || echo 1)" 1
check "비밀번호가 없으면 SMOKE_PASSWORD를 안내" "$(contains "$(out)" SMOKE_PASSWORD)" yes

for mode in evidence_only withheld; do
  serve "$mode"
  check "결과가 $mode: 0이 아닌 종료 코드" "$(run_smoke "$base")" 1
  check "결과가 $mode: 상태를 알림" "$(contains "$(out)" "$mode")" yes
done

serve no_citation
check "인용이 없는 answered: 실패" "$(run_smoke "$base")" 1
serve chunk_404
check "인용 청크를 열 수 없으면 실패" "$(run_smoke "$base")" 1
serve file_404
check "원본 파일을 열 수 없으면 실패" "$(run_smoke "$base")" 1
# 한 줄 JSON에 같은 키가 둘 이상이면 첫 값을 쓴다(첫 조직, 첫 시드 질문).
serve dup_keys
check "같은 키가 둘이면 첫 값을 씀: 종료 코드" "$(run_smoke "$base")" 0
check "같은 키가 둘이면 첫 값을 씀: 첫 조직으로 질의" "$(grep -c 'POST /api/v1/organizations/org-fake-1/queries/' "$log")" 1
check "같은 키가 둘이면 첫 값을 씀: 첫 시드 질문으로 질의" "$(grep -c 'QUESTION 발주 승인은 누가 하나요?' "$log")" 1

serve no_seed
check "시드 질문이 없으면 실패" "$(run_smoke "$base")" 1
check "시드 질문이 없으면 시드를 안내" "$(contains "$(out)" "시드")" yes

finish "smoke.sh 시험"
