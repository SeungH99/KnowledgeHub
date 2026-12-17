#!/usr/bin/env bash
# 시험용 가짜 aws 명령. 실제 AWS에 요청하지 않는다. S3를 FAKE_S3_DIR 아래 폴더로 흉내 낸다.
#   FAKE_S3_DIR   버킷 폴더들이 들어 있는 곳(s3://버킷/키 -> $FAKE_S3_DIR/버킷/키)
#   FAKE_AWS_LOG  호출을 한 줄씩 적는 파일(없으면 적지 않는다)
#   FAKE_AWS_FAIL 공백으로 구분한 실패 조건. up:<부분 문자열>이면 그 키로의 업로드가, down:<부분 문자열>이면 그 키의 내려받기가, ls면 모든 목록이, ls:<부분 문자열>이면 주소(s3://버킷/접두사/)에 그 부분 문자열이 든 목록만 실패한다(오류 글을 표준 오류에 쓰고 FAKE_AWS_LS_CODE로 끝난다).
#   FAKE_AWS_LS_CODE 목록 실패의 종료 코드(기본 254, CLI v2의 서비스 오류 종료 코드). 실제 실패 코드는 v1이 255, v2가 252~255다.
#   FAKE_AWS_LS_ERROR 목록 실패 때 표준 오류에 쓸 글(없으면 "list failed: <주소>"). 오류 글 안의 호출 주체 ARN 가림 같은 시험에 쓴다.
# 지원하는 명령: aws s3 cp <원본> <대상>, aws s3 ls s3://버킷/접두사/
# 실제 aws s3 ls처럼 하위 폴더는 `PRE 이름/` 줄(PRE 줄이 먼저)로, 파일은 객체 줄로 찍는다. 줄을 하나라도 찍었으면 0, 하나도 찍지 못했으면(폴더가 없거나 비어 있으면) 1로 끝난다.
# 그 밖의 명령(특히 rm, sync, delete)은 실패로 끝나고 "unsupported"를 기록한다. KH 스크립트는 S3 객체를 지우지 않아야 한다.
set -u
log() { [ -z "${FAKE_AWS_LOG:-}" ] || echo "$*" >> "$FAKE_AWS_LOG"; }
fails() {
  local entry
  for entry in ${FAKE_AWS_FAIL:-}; do
    case "$entry" in "$1"*) [[ "$2" == *"${entry#"$1"}"* ]] && return 0 ;; esac
  done
  return 1
}
path_of() { echo "$FAKE_S3_DIR/${1#s3://}"; }

log "aws $* region=${AWS_DEFAULT_REGION:-unset}"
# --로 시작하는 옵션은 무시한다(--only-show-errors 등).
args=()
for arg in "$@"; do case "$arg" in --*) ;; *) args+=("$arg") ;; esac; done
set -- "${args[@]}"
if [ "${1:-}" = s3 ] && [ "${2:-}" = cp ]; then
  src=$3 dst=$4
  case "$dst" in
    s3://*)
      if fails "up:" "$dst"; then echo "upload failed: $dst" >&2; exit 1; fi
      mkdir -p "$(dirname "$(path_of "$dst")")"
      cp "$src" "$(path_of "$dst")" ;;
    *)
      if fails "down:" "$src"; then echo "download failed: $src" >&2; exit 1; fi
      [ -f "$(path_of "$src")" ] || { echo "download failed: not found $src" >&2; exit 1; }
      cp "$(path_of "$src")" "$dst" ;;
  esac
  exit 0
fi
if [ "${1:-}" = s3 ] && [ "${2:-}" = ls ]; then
  if fails "ls" "ls" || fails "ls:" "$3"; then echo "${FAKE_AWS_LS_ERROR:-list failed: $3}" >&2; exit "${FAKE_AWS_LS_CODE:-254}"; fi
  dir=$(path_of "$3")
  printed=0
  if [ -d "$dir" ]; then
    # 실제 CLI처럼 하위 접두를 먼저 `PRE 이름/` 줄로 찍는다(앞 공백 27칸).
    for file in "$dir"*/; do
      [ -d "$file" ] || continue
      printf '%27sPRE %s/\n' '' "$(basename "$file")"
      printed=1
    done
    for file in "$dir"*; do
      [ -f "$file" ] || continue
      stamp=${FAKE_AWS_LS_TIME:-$(date -u -r "$file" '+%Y-%m-%d %H:%M:%S')}
      printf '%s %10d %s\n' "$stamp" "$(wc -c < "$file")" "$(basename "$file")"
      printed=1
    done
  fi
  # 실제 CLI(awscli/customizations/s3/subcommands.py ListCommand)는 첫 쪽에 결과가 없으면 1로 끝난다(`if self._empty_result and self._at_first_page: return 1`).
  [ "$printed" -eq 1 ] || exit 1
  exit 0
fi
log "unsupported"
echo "fake aws: unsupported command: $*" >&2
exit 2
