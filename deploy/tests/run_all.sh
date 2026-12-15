#!/usr/bin/env bash
# 컨테이너 스택 없이 도는 배포 시험을 모두 실행한다(CI의 deploy job과 로컬이 같은 목록을 쓴다).
#   bash deploy/tests/run_all.sh
# 스택이 필요한 test_backup_restore_stack.sh는 여기에 없다(CI의 백엔드 job이 스택 위에서 돌린다).
# 필요한 것: bash, docker compose(2.24.4 이상), jq, curl, python3(또는 py -3).
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
failed=0
for test in test_compose_prod.sh test_deploy.sh test_smoke.sh test_backup.sh test_restore.sh test_health_check.sh test_ssm_run.sh test_ops_scripts.sh; do
  echo "=== $test"
  bash "$here/$test" || failed=$((failed + 1))
done
echo "=== test_check_prod_image.py"
if command -v python3 > /dev/null 2>&1 && python3 -c 'import sys' > /dev/null 2>&1; then py=(python3); else py=(py -3); fi
"${py[@]}" -m unittest discover -s "$here" -p "test_check_prod_image.py" || failed=$((failed + 1))
echo "=== test_workflows.py"
"${py[@]}" -m unittest discover -s "$here" -p "test_workflows.py" || failed=$((failed + 1))
echo "=== test_cfn_template.py"
"${py[@]}" -m unittest discover -s "$here" -p "test_cfn_template.py" || failed=$((failed + 1))

if [ "$failed" -gt 0 ]; then
  echo "배포 시험 실패: ${failed}개 파일" >&2
  exit 1
fi
echo "배포 시험 모두 통과"
