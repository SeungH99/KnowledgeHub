"""워크플로 파일의 정적 검사(AWS와 GitHub에 요청하지 않는다).

    python -m unittest discover -s deploy/tests -p "test_workflows.py"

- 서버에서 도는 명령의 SSM 제한 시간이 deploy.sh의 최악 경로보다 길다.
- 러너 로그가 공개이므로 AWS 자격 증명 단계가 계정 ID를 가린다.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
SERVER_WORKFLOWS = ["deploy.yml", "backup.yml", "cleanup-daily.yml", "health-check.yml"]


def read(path):
    return Path(path).read_text(encoding="utf-8")


def number(pattern, text, label):
    match = re.search(pattern, text)
    assert match, f"{label}을(를) 찾지 못했다"
    return int(match.group(1))


class MaskAccountIdTest(unittest.TestCase):
    def test_every_aws_credentials_step_masks_the_account_id(self):
        for name in SERVER_WORKFLOWS:
            text = read(WORKFLOWS / name)
            parts = text.split("uses: aws-actions/configure-aws-credentials@v6")
            self.assertEqual(len(parts), 2, name)
            # 이 단계의 with 블록: 다음 단계("\n      - ")가 시작하기 전까지
            step = parts[1].split("\n      - ")[0]
            self.assertRegex(step, r"mask-aws-account-id:\s*true", name)


class DeployTimeoutTest(unittest.TestCase):
    """deploy.sh의 최악 경로(잠금 대기, 스냅샷, 배포 실패 뒤 되돌리기까지 두 번의 pull, 정지, 기동 대기, smoke)보다 길어야 한다."""

    def worst_case_seconds(self):
        deploy = read(ROOT / "deploy" / "deploy.sh")
        smoke = read(ROOT / "deploy" / "smoke.sh")
        compose = read(ROOT / "compose.prod.yaml")
        lock = number(r"flock -w (\d+)", deploy, "잠금 대기")
        wait = number(r"--wait-timeout (\d+)", deploy, "기동 대기")
        grace = number(r"stop_grace_period:\s*(\d+)s", compose, "정지 유예")
        curl_max = number(r"--max-time (\d+)\)", smoke, "curl 한 번의 최대 시간")
        query = number(r"query_timeout=\$\{SMOKE_QUERY_TIMEOUT:-(\d+)\}", smoke, "질문 하나의 질의 대기")
        questions = number(r"max_questions=\$\{SMOKE_MAX_QUESTIONS:-(\d+)\}", smoke, "시드 질문 최대 수")
        # smoke의 curl 호출 수: http 함수 호출과 ERP 확인의 curl 한 번. 질의 curl은 시드 질문마다 한 번이라 따로 센다.
        # 호출을 더하면 이 시험이 실패해 값을 다시 세게 한다.
        calls = len(re.findall(r'\bhttp (?:"|--)', smoke)) + 1
        self.assertEqual(calls, 10, "smoke.sh의 curl 호출 수가 바뀌었다. 최악 경로를 다시 센다")
        smoke_worst = calls * curl_max + questions * query
        pull = 120  # 이미지 받기. 코드에 제한이 없어 가정한 값이다.
        snapshot = 120  # 배포 전 DB 덤프. 코드에 제한이 없어 가정한 값이다.
        return lock + snapshot + 2 * (pull + grace + wait + smoke_worst)

    def test_ssm_timeout_and_job_timeout_cover_the_worst_case(self):
        text = read(WORKFLOWS / "deploy.yml")
        ssm = number(r'deploy/ssm-run\.sh "deploy [^"]*" (\d+)', text, "SSM 제한 시간")
        job = re.search(r"^  deploy:\n(?:.*\n)*?\s+timeout-minutes:\s*(\d+)", text, re.MULTILINE)
        self.assertIsNotNone(job)
        worst = self.worst_case_seconds()
        self.assertGreater(ssm, worst, f"SSM 제한 시간 {ssm}초가 최악 경로 {worst}초보다 짧다")
        # ssm-run.sh는 제한 시간 뒤 1분을 더 기다린다. job 제한은 그보다도 길어야 한다.
        self.assertGreater(int(job.group(1)) * 60, ssm + 60)

    def test_query_wait_per_question_covers_the_server_generation_worst_case(self):
        """질문 하나의 질의 대기(smoke.sh 기본값)는 서버의 생성 최악 시간(재시도를 포함한 벽시계)보다 길어야 한다.
        짧으면 공급자가 느린 날 정상 배포가 질의 요청 시간 초과로 실패하고 되돌려진다."""
        smoke = read(ROOT / "deploy" / "smoke.sh")
        limits = read(ROOT / "backend" / "config" / "limits.py")
        query = number(r"query_timeout=\$\{SMOKE_QUERY_TIMEOUT:-(\d+)\}", smoke, "질문 하나의 질의 대기")
        request = number(r"(?m)^GENERATION_REQUEST_TIMEOUT_SECONDS\s*=\s*(\d+)", limits, "생성 요청 한 번의 제한")
        retries = number(r"(?m)^GENERATION_MAX_RETRIES\s*=\s*(\d+)", limits, "생성 재시도 횟수")
        retry_wait = number(r"(?m)^GENERATION_RETRY_AFTER_CAP_SECONDS\s*=\s*(\d+)", limits, "재시도 대기 상한")
        worst = (retries + 1) * request + retries * retry_wait
        self.assertGreater(query, worst, f"질문 하나의 질의 대기 {query}초가 서버의 생성 최악 시간 {worst}초보다 짧다")

    def test_ssm_run_waits_longer_than_the_command_timeout(self):
        script = read(ROOT / "deploy" / "ssm-run.sh")
        self.assertIn("timeout_seconds / (poll > 0 ? poll : 1) + 6", script)


if __name__ == "__main__":
    unittest.main()
