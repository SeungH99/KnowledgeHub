#!/usr/bin/env bash
# 배포된 스택이 제대로 응답하는지 바깥에서 확인한다(시스템 아키텍처 8.1 배포 스모크).
#   deploy/smoke.sh <기준 URL>          예: 서버에서는 https://<KH 호스트>, 로컬 시험에서는 http://127.0.0.1:3300
# 환경 변수:
#   SMOKE_BASE_URL    기준 URL(인자가 없을 때)
#   SMOKE_MODE        full(기본) 또는 infra. infra는 로그인과 질의를 건너뛴다(시드 전의 첫 배포, 바깥 러너).
#   SMOKE_USERNAME    질의에 쓰는 계정 이름(기본 admin-all, seed_demo가 만든 가상 계정)
#   SMOKE_PASSWORD    그 계정의 비밀번호(서버 .env의 DEMO_PASSWORD). full에서 필요하다. 출력하지 않는다.
#   SMOKE_ERP_URL     있으면 ERP 호스트의 응답이 KH 것이 아닌지 확인한다. 없으면 건너뛴다. 연결하지 못하면 경고만 남기고 넘어간다.
#   SMOKE_CACERT      자체 서명 인증서를 쓰는 로컬 시험용 CA 파일
#   SMOKE_QUERY_TIMEOUT  질문 하나의 질의 스트림을 기다리는 최대 초(기본 120, 서버의 생성 최악 시간 100초보다 길어야 한다)
#   SMOKE_MAX_QUESTIONS  시드 질문을 목록 순서대로 묻는 최대 개수(기본 3, 1 이상의 정수)
# 확인하는 것: ready(DB, 마이그레이션, 확장 vector·pg_bigm·ltree), 화면 서버, (ERP 호스트 구분), 로그인, 시드 질문을 차례로 물어 하나가 answered인지,
# 그 인용의 원문 위치와 원본 파일 열람.
#   질문마다 새 대화다. answered이고 인용이 있으면 더 묻지 않는다. 공급자 호출은 성공했으나 답이 인용 대조를 통과하지 못한 두 결과
#   (evidence_only와 CITATION_CHECK_FAILED, withheld와 NO_VERIFIED_CITATION)는 경고만 남기고 다음 질문을 묻는다.
#   그 밖의 결과(공급자 오류, 키 누락, 한도, 근거 없음 등)는 바로 실패하고, 사유에 맞춰 안내한다: 공급자의 일시적인 오류(PROVIDER_RATE_LIMITED,
#   PROVIDER_TIMEOUT, PROVIDER_ERROR)는 다시 배포하라고, 답을 쓸 수 없는 경우(PROVIDER_REFUSED, PROVIDER_TRUNCATED, PROVIDER_EMPTY)는 시드 질문과
#   생성 설정을, 그 밖의 공급자 사유와 GENERATION_DISABLED는 공급자 설정(키, 모델)을 확인하라고 한다. 물은 질문이 모두 넘어가는 결과로 끝나도 실패한다.
# 질의는 실제 생성 공급자를 부른다(서버 .env에 키가 있으면 Anthropic 1건에서 SMOKE_MAX_QUESTIONS건까지). 서버에서만 이 방식으로 돌린다.
# smoke_query 관리 명령은 쓰지 않는다. 그 명령은 컨테이너 안에서 http로 부르며 Origin을 보내지 않아 보안 쿠키(Secure)와 HTTPS CSRF 검사를 지나지 못한다.
set -euo pipefail

base=${1:-${SMOKE_BASE_URL:-}}
[ -n "$base" ] || { echo "사용법: deploy/smoke.sh <기준 URL>" >&2; exit 1; }
base=${base%/}
mode=${SMOKE_MODE:-full}
username=${SMOKE_USERNAME:-admin-all}
erp_url=${SMOKE_ERP_URL:-}
query_timeout=${SMOKE_QUERY_TIMEOUT:-120}
max_questions=${SMOKE_MAX_QUESTIONS:-3}
origin=$(echo "$base" | sed -E 's#^(https?://[^/]+).*#\1#')

fail() { echo "smoke 실패: $*" >&2; exit 1; }
pass() { echo "통과: $*"; }
case "$mode" in full | infra) ;; *) fail "SMOKE_MODE는 full 또는 infra여야 한다: $mode" ;; esac
case "$max_questions" in '' | *[!0-9]*) fail "SMOKE_MAX_QUESTIONS는 1 이상의 정수여야 한다: $max_questions" ;; esac
[ "$max_questions" -ge 1 ] || fail "SMOKE_MAX_QUESTIONS는 1 이상의 정수여야 한다: $max_questions"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
jar=$work/cookies

curl_args=(--silent --show-error --max-time 15)
if [ -n "${SMOKE_CACERT:-}" ]; then curl_args+=(--cacert "$SMOKE_CACERT"); fi

# 응답 본문을 $work/body에 두고 상태 코드를 출력한다. 연결 자체가 실패하면 smoke를 실패시킨다.
http() {
  local code
  code=$(curl "${curl_args[@]}" --output "$work/body" --write-out '%{http_code}' --cookie "$jar" --cookie-jar "$jar" "$@" 2> "$work/curl-error") ||
    fail "연결할 수 없다: $1 $(tr '\n' ' ' < "$work/curl-error")"
  echo "$code"
}
body() { cat "$work/body"; }
# JSON 문자열 안에 넣을 값의 역슬래시와 따옴표를 이스케이프한다.
json_escape() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
# 입력에서 "키": "값"의 첫 값을 돌려준다. 한 줄 JSON에 같은 키가 둘 이상이어도 첫 값이다. 없으면 빈 문자열이다.
first_match() { { grep -o "\"$1\": *\"[^\"]*\"" || true; } | head -n 1 | sed 's/^[^:]*: *"//; s/"$//'; }

# 1. ready: DB, 마이그레이션, 확장 3개. extensions 키는 KH의 응답에만 있다(다른 서비스가 대신 응답하는 것을 가린다).
code=$(http "$base/api/v1/health/ready/")
if [ "$code" != 200 ]; then
  fail "ready가 200이 아니다: $code $(body | head -c 300)"
fi
body | grep -q '"extensions"' || fail "ready 응답이 KH의 것이 아니다(extensions 항목이 없다): $(body | head -c 200)"
body | grep -q '"missing": *\[\]' || fail "DB 확장이 빠졌다: $(body | head -c 300)"
pass "ready 200, DB 확장 vector, pg_bigm, ltree 모두 있음, 마이그레이션 적용됨"

# 2. 화면 서버가 응답한다.
[ "$(http "$base/healthz")" = 200 ] || fail "화면 서버 /healthz가 200이 아니다"
[ "$(http "$base/login")" = 200 ] || fail "/login이 200이 아니다"
pass "화면 서버 /healthz, /login 200"

# 3. ERP 호스트의 응답이 KH의 것이 아니다(Host별 응답이 섞이지 않는다). 값이 주어졌을 때만 한다.
# ERP 호스트에 연결하지 못하면 판단할 수 없으므로 경고만 남기고 넘어간다(ERP 점검 중이어도 KH 배포가 되돌려지지 않게).
# 출력은 공개 Actions 로그에 남으므로 ERP 주소와 curl의 오류 글은 쓰지 않고 curl 종료 코드만 쓴다.
if [ -n "$erp_url" ]; then
  erp_rc=0
  code=$(curl "${curl_args[@]}" --output "$work/body" --write-out '%{http_code}' "${erp_url%/}/api/v1/health/ready/" 2> /dev/null) || erp_rc=$?
  if [ "$erp_rc" != 0 ]; then
    echo "경고: ERP 호스트에 연결하지 못해 응답 구분을 확인하지 못했다(curl 종료 코드 $erp_rc). 이 확인은 건너뛴다." >&2
  else
    if body | grep -q '"extensions"'; then fail "ERP 호스트가 KH의 응답을 낸다(Host별 라우팅이 섞였다)"; fi
    pass "ERP 호스트 응답이 KH의 것이 아님(상태 $code)"
  fi
else
  echo "건너뜀: SMOKE_ERP_URL이 없어 ERP 호스트 응답은 확인하지 않는다."
fi

if [ "$mode" = infra ]; then
  echo "건너뜀: SMOKE_MODE=infra라 로그인과 질의, 원문 열람은 확인하지 않는다."
  echo "smoke 통과(infra): $base"
  exit 0
fi

[ -n "${SMOKE_PASSWORD:-}" ] || fail "SMOKE_PASSWORD가 없다. 서버 .env의 DEMO_PASSWORD와 시드(deploy/first-seed.sh)가 필요하다."

# 4. 로그인. 브라우저처럼 Origin을 보낸다(HTTPS에서 CSRF 검사가 Origin을 본다).
http "$base/api/v1/auth/csrf/" > /dev/null
token=$(body | first_match csrf_token)
[ -n "$token" ] || fail "CSRF 토큰을 읽지 못했다"
printf '{"username": "%s", "password": "%s"}' "$(json_escape "$username")" "$(json_escape "$SMOKE_PASSWORD")" > "$work/login.json"
code=$(http --request POST --header "Origin: $origin" --header "Content-Type: application/json" --header "X-CSRFToken: $token" --data "@$work/login.json" "$base/api/v1/auth/login/")
rm -f "$work/login.json"
[ "$code" = 200 ] || fail "로그인 실패: 계정 $username, 상태 $code (시드와 DEMO_PASSWORD를 확인한다)"
org=$(body | first_match id)
[ -n "$org" ] || fail "로그인 응답에서 조직을 읽지 못했다"
pass "로그인 $username"
http "$base/api/v1/auth/csrf/" > /dev/null
token=$(body | first_match csrf_token)

# 5. 시드 질문을 목록 순서대로 최대 SMOKE_MAX_QUESTIONS개까지 묻는다. answered이고 인용이 있으면 통과한다.
# 공급자 호출은 성공했지만 답이 인용 대조를 통과하지 못한 두 결과(evidence_only/CITATION_CHECK_FAILED, withheld/NO_VERIFIED_CITATION)만
# 경고를 남기고 다음 질문으로 넘어간다. 그 밖의 결과는 바로 실패한다(공급자 4xx 설정 오류와 키 누락은 evidence_only로 떨어진다).
# 질문마다 새 대화다(요청 본문은 질문뿐이다). 출력은 공개 로그에 남으므로 질문 글은 쓰지 않고 몇 번째인지만 쓴다.
api=$base/api/v1/organizations/$org
code=$(http "$api/seed-questions/")
[ "$code" = 200 ] || fail "시드 질문 목록이 200이 아니다: $code"
{ body | grep -o '"text": *"[^"]*"' || true; } | head -n "$max_questions" | sed 's/^[^:]*: *"//; s/"$//' > "$work/questions"
total=$(wc -l < "$work/questions" | tr -d ' ')
[ "$total" -ge 1 ] || fail "시드 질문이 없다. seed_questions와 시드 코퍼스가 필요하다(deploy/first-seed.sh)."
chunk=
last=
k=0
while [ "$k" -lt "$total" ]; do
  k=$((k + 1))
  printf '{"question": "%s"}' "$(json_escape "$(sed -n "${k}p" "$work/questions")")" > "$work/query.json"
  code=$(curl "${curl_args[@]}" --max-time "$query_timeout" --no-buffer --output "$work/sse" --write-out '%{http_code}' \
    --cookie "$jar" --cookie-jar "$jar" --request POST --header "Origin: $origin" --header "Accept: text/event-stream" \
    --header "Content-Type: application/json" --header "X-CSRFToken: $token" --data "@$work/query.json" "$api/queries/" 2> "$work/curl-error") ||
    fail "질의 요청이 끝나지 않았다(시드 질문 ${k}번째): $(tr '\n' ' ' < "$work/curl-error")"
  [ "$code" = 200 ] || fail "질의가 200이 아니다(시드 질문 ${k}번째): $code $(head -c 300 "$work/sse")"
  result=$(awk '/^event: result/ { getline; print; exit }' "$work/sse")
  if [ -z "$result" ]; then
    fail "질의 스트림에 result 이벤트가 없다(시드 질문 ${k}번째): $(grep -A1 '^event: error' "$work/sse" | tr '\n' ' ' | head -c 300)"
  fi
  status=$(echo "$result" | grep -o '"status": *"[a-z_]*"' | head -n 1 | sed 's/.*: *"\(.*\)"/\1/')
  reason=$(echo "$result" | first_match reason)
  if [ "$status" = answered ]; then
    chunk=$(echo "$result" | sed 's/.*"citations": *\[//; s/\].*//' | first_match chunk_id)
    [ -n "$chunk" ] || fail "answered인데 인용이 없다(시드 질문 ${k}번째)"
    break
  fi
  case "$status/$reason" in
    evidence_only/CITATION_CHECK_FAILED | withheld/NO_VERIFIED_CITATION)
      last="$status ($reason)"
      next=
      if [ "$k" -lt "$total" ]; then next=" 다음 시드 질문을 묻는다."; fi
      echo "경고: 시드 질문 ${k}번째: $last. 공급자 호출은 성공했고 답이 인용 대조를 통과하지 못했다.$next" >&2
      continue
      ;;
  esac
  case "$reason" in
    PROVIDER_RATE_LIMITED | PROVIDER_TIMEOUT | PROVIDER_ERROR) hint=" 공급자 쪽의 일시적인 오류나 지연일 수 있다. 잠시 뒤 다시 배포한다." ;;
    PROVIDER_REFUSED | PROVIDER_TRUNCATED | PROVIDER_EMPTY) hint=" 공급자 호출은 됐지만 답을 쓸 수 없다(거절, 잘림, 빈 답). 시드 질문과 생성 설정을 확인한다." ;;
    PROVIDER_NOT_CONFIGURED | PROVIDER_INVALID_REQUEST | GENERATION_DISABLED | PROVIDER_*) hint=" 생성 공급자 설정(키, 모델)을 확인한다." ;;
    SESSION_QUOTA_REACHED | DAILY_SPEND_CAP_REACHED) hint=" 생성 한도에 걸렸다. 서버의 한도 설정과 오늘 사용량을 확인한다." ;;
    NO_ALLOWED_EVIDENCE) hint=" 시드 코퍼스와 색인을 확인한다(deploy/first-seed.sh)." ;;
    *) hint= ;;
  esac
  if [ -n "$hint" ]; then hint=".$hint"; fi
  fail "질의 결과가 answered가 아니다: $status ($reason)$hint"
done
[ -n "$chunk" ] || fail "시드 질문 ${total}개가 모두 answered가 아니다(마지막: $last). 공급자 호출은 성공했다(키와 모델은 동작한다). 답이 인용 대조를 통과하지 못했다. 시드 질문과 생성 품질을 확인한다."
pass "시드 질의가 answered, 인용 있음(시드 질문 ${k}번째)"

# 6. 인용의 원문 위치(청크)와 원본 파일을 연다.
code=$(http "$api/chunks/$chunk/")
[ "$code" = 200 ] || fail "인용 청크를 열 수 없다: $code"
body | grep -q '"location_label"' || fail "인용 청크 응답에 위치가 없다"
file_url=$(body | first_match file_url)
[ -n "$file_url" ] || fail "인용 청크 응답에 원본 파일 주소가 없다"
code=$(http "$base$file_url")
[ "$code" = 200 ] || fail "원본 파일을 열 수 없다: $code"
pass "원문 1쪽(인용 위치)과 원본 파일 열람"

echo "smoke 통과: $base"
