#!/usr/bin/env bash
# GitHub Actions 러너에서 SSM Run Command로 서버에서 명령 하나를 실행하고 끝날 때까지 기다려 출력과 결과를 가져온다.
#   INSTANCE_ID=<인스턴스 ID> deploy/ssm-run.sh <설명> <제한 시간(초)> <서버에서 실행할 셸 명령>
# 워크플로(deploy, backup, cleanup-daily, health-check)가 함께 쓴다. AWS 자격 증명은 워크플로가 OIDC로 맡은 역할이 준다.
# 종료 코드: SSM 상태가 Success이면 0, 아니면 1. 서버의 표준 출력은 이 스크립트의 표준 출력으로, 표준 오류는 표준 오류로 낸다.
# 필요한 것: aws CLI, jq. SSM_POLL_SECONDS(기본 10)는 시험에서 줄인다.
set -euo pipefail

comment=${1:?사용법: deploy/ssm-run.sh <설명> <제한 시간(초)> <명령>}
timeout_seconds=${2:?사용법: deploy/ssm-run.sh <설명> <제한 시간(초)> <명령>}
command_text=${3:?사용법: deploy/ssm-run.sh <설명> <제한 시간(초)> <명령>}
instance=${INSTANCE_ID:-}
[ -n "$instance" ] || { echo "INSTANCE_ID가 없다(Secrets의 DEPLOY_INSTANCE_ID)." >&2; exit 1; }
poll=${SSM_POLL_SECONDS:-10}
error_file=${RUNNER_TEMP:-/tmp}/ssm-error

# 명령 본문은 따옴표가 섞여 있어 JSON 문자열로 안전하게 만든다.
parameters=$(jq -cn --arg command "$command_text" --arg timeout "$timeout_seconds" '{commands: [$command], executionTimeout: [$timeout]}')
command_id=$(aws ssm send-command \
  --instance-ids "$instance" \
  --document-name AWS-RunShellScript \
  --comment "$comment" \
  --parameters "$parameters" \
  --query Command.CommandId --output text) || { echo "SSM 명령을 보내지 못했다." >&2; exit 1; }

# 제한 시간 동안 기다리고 전달 지연 여유로 1분을 더한다.
attempts=$((timeout_seconds / (poll > 0 ? poll : 1) + 6))
status=Pending
for _ in $(seq 1 "$attempts"); do
  sleep "$poll"
  # 명령이 인스턴스에 아직 전달되지 않았을 때만 기다린다. 권한 오류 같은 다른 실패는 바로 보여 준다.
  if ! status=$(aws ssm get-command-invocation \
    --command-id "$command_id" --instance-id "$instance" \
    --query Status --output text 2> "$error_file"); then
    if grep -q InvocationDoesNotExist "$error_file"; then
      status=Pending
    else
      cat "$error_file" >&2
      exit 1
    fi
  fi
  case "$status" in
    Pending | InProgress | Delayed) ;;
    *) break ;;
  esac
done

aws ssm get-command-invocation --command-id "$command_id" --instance-id "$instance" \
  --query StandardOutputContent --output text
aws ssm get-command-invocation --command-id "$command_id" --instance-id "$instance" \
  --query StandardErrorContent --output text >&2
echo "SSM 상태: $status"
case "$status" in
  Pending | InProgress | Delayed) echo "SSM 명령이 제한 시간 안에 끝나지 않았다($status)." >&2 ;;
esac
[ "$status" = "Success" ]
