#!/usr/bin/env bash
# deploy/ssm-run.sh를 가짜 aws로 확인한다.
#   bash deploy/tests/test_ssm_run.sh
# 실제 AWS에 요청하지 않는다. 필요한 것: jq.
set -euo pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck source=deploy/tests/helpers.sh
. "$repo/deploy/tests/helpers.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

setup() {
  rm -rf "$work/bin" "$work/stub"
  mkdir -p "$work/bin" "$work/stub"
  : > "$work/stub/calls"
  # 상태를 한 줄씩 돌려준다(상태 조회 때마다 한 줄을 소비하고, 마지막 줄은 계속 돌려준다).
  printf 'Pending\nInProgress\nSuccess\n' > "$work/stub/statuses"
  echo "배포 완료: abc" > "$work/stub/stdout"
  echo "" > "$work/stub/stderr"
  cat > "$work/bin/aws" <<'STUB'
#!/usr/bin/env bash
echo "aws $*" >> "$STUB/calls"
[ "$1 $2" = "ssm send-command" ] && {
  [ ! -f "$STUB/send_fails" ] || { echo "AccessDeniedException: not allowed" >&2; exit 254; }
  # 보낸 명령 본문을 확인할 수 있게 남긴다.
  echo "$@" > "$STUB/sent"
  echo "command-id-1"
  exit 0
}
if [ "$1 $2" = "ssm get-command-invocation" ]; then
  case "$*" in
    *StandardOutputContent*) cat "$STUB/stdout" ;;
    *StandardErrorContent*) cat "$STUB/stderr" ;;
    *)
      if [ -f "$STUB/status_error" ]; then cat "$STUB/status_error" >&2; exit 254; fi
      line=$(head -n 1 "$STUB/statuses")
      if [ "$(wc -l < "$STUB/statuses")" -gt 1 ]; then sed -i '1d' "$STUB/statuses"; fi
      case "$line" in
        InvocationDoesNotExist) echo "An error occurred (InvocationDoesNotExist) when calling the GetCommandInvocation operation" >&2; sed -i '1d' "$STUB/statuses"; exit 254 ;;
      esac
      echo "$line" ;;
  esac
fi
STUB
  chmod +x "$work/bin/aws"
}

ssm() {
  local code=0
  env "$@" STUB="$work/stub" SSM_POLL_SECONDS=0 RUNNER_TEMP="$work" PATH="$work/bin:$PATH" \
    bash "$repo/deploy/ssm-run.sh" "테스트 명령" 60 'cd /opt/knowledgehub/app && echo "hello" && deploy/backup.sh' > "$work/output" 2> "$work/error" || code=$?
  echo "$code"
}
output() { cat "$work/output"; }

setup
check "성공: 종료 코드" "$(ssm INSTANCE_ID=i-fake)" 0
check "성공: 서버 출력을 보여줌" "$(contains "$(output)" "배포 완료: abc")" yes
check "성공: SSM 상태를 출력" "$(contains "$(output)" "SSM 상태: Success")" yes
check "성공: AWS-RunShellScript 문서로 보냄" "$(contains "$(cat "$work/stub/sent")" "AWS-RunShellScript")" yes
check "성공: 명령 본문(따옴표 포함)이 그대로 전달됨" "$(contains "$(cat "$work/stub/sent")" 'echo \"hello\"')" yes
check "성공: 인스턴스 ID가 전달됨" "$(contains "$(cat "$work/stub/sent")" "i-fake")" yes
check "성공: 실행 제한 시간이 전달됨" "$(contains "$(cat "$work/stub/sent")" 'executionTimeout')" yes

setup
printf 'InProgress\nFailed\n' > "$work/stub/statuses"
echo "배포 실패: abc" > "$work/stub/stdout"
echo "smoke 실패: ready" > "$work/stub/stderr"
check "서버 명령 실패: 0이 아닌 종료 코드" "$(ssm INSTANCE_ID=i-fake)" 1
check "서버 명령 실패: 서버 출력을 보여줌" "$(contains "$(output)" "배포 실패: abc")" yes
check "서버 명령 실패: 서버 오류 출력을 보여줌" "$(contains "$(cat "$work/error")" "smoke 실패: ready")" yes
check "서버 명령 실패: 상태를 출력" "$(contains "$(output)" "SSM 상태: Failed")" yes

setup
printf 'InvocationDoesNotExist\nPending\nSuccess\n' > "$work/stub/statuses"
check "명령이 아직 전달되지 않았으면(InvocationDoesNotExist) 기다린다" "$(ssm INSTANCE_ID=i-fake)" 0

setup
echo "AccessDeniedException: not authorized" > "$work/stub/status_error"
check "권한 오류는 기다리지 않고 바로 실패" "$(ssm INSTANCE_ID=i-fake)" 1
check "권한 오류: 오류 내용을 보여줌" "$(contains "$(cat "$work/error")" "AccessDeniedException")" yes

setup
touch "$work/stub/send_fails"
check "send-command 실패: 0이 아닌 종료 코드" "$(ssm INSTANCE_ID=i-fake)" 1

setup
printf 'InProgress\n' > "$work/stub/statuses"
check "끝나지 않으면 제한 횟수 뒤 실패" "$(ssm INSTANCE_ID=i-fake)" 1
check "끝나지 않음: 시간 초과를 알림" "$(contains "$(cat "$work/error")" "끝나지 않았다")" yes

setup
check "INSTANCE_ID가 없으면 거부" "$(ssm INSTANCE_ID=)" 1
check "INSTANCE_ID가 없으면 AWS를 부르지 않음" "$(grep -c . "$work/stub/calls" || true)" 0

finish "ssm-run.sh 시험"
