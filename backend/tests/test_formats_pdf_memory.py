"""PDF 파싱 메모리 회귀(0단계 측정 기록 2절: pdfplumber는 처리한 쪽의 캐시를 비우고 쪽 객체를 버려야 한다).

100쪽(구조 상한)짜리 합성 PDF를 새 프로세스에서 파싱하고 그 프로세스의 /proc/self/status VmHWM(최대 상주 메모리)을 읽는다.
메모리 수치(같은 표기로 README, library/formats/pdf.py에도 있다):
  0단계 측정 기록 2절(extract_text_lines, 300쪽): 쪽 객체 버림 80 MiB, flush_cache()만 857 MiB, 정리 없음 1,365 MiB.
  이 구현(extract_words, 이슈 4가 합성 100쪽의 VmHWM으로 다시 잼): 버림 51.2 MiB, flush_cache()만 51.2 MiB, 정리 없음 449.1 MiB.
이 시험은 정리 없음(449.1 MiB)을 막는다. 쪽 객체 버림만 빠지는 회귀는 이 구현에서 메모리로는 안 보여서
test_formats_pdf.py의 쪽 객체 생존 시험이 막는다.
Linux 컨테이너에서만 의미가 있다(/proc이 없으면 건너뛴다).
"""

import os
import random
import subprocess
import sys

import pytest

from tests import format_samples

# 정리한 경우(51.2 MiB)와 정리 없음(449.1 MiB) 사이에 둔 상한. 실행 환경 차이를 견딜 만큼 넉넉하다.
VMHWM_LIMIT_MIB = 150
PAGES = 100

CHILD = """
import sys
from library.formats import pdf

blocks = pdf.parse(sys.argv[1])
hwm = 0.0
for line in open("/proc/self/status"):
    if line.startswith("VmHWM"):
        hwm = int(line.split()[1]) / 1024
print(len(blocks), round(hwm, 1))
"""

pytestmark = pytest.mark.skipif(not os.path.exists("/proc/self/status"), reason="Linux /proc 필요")


def parse_in_child(path):
    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(path)],
        capture_output=True,
        text=True,
        timeout=180,
        env={**os.environ, "PYTHONPATH": os.getcwd()},
    )
    assert result.returncode == 0, result.stderr[-2000:]
    count, hwm = result.stdout.split()
    return int(count), float(hwm)


def test_parsing_a_hundred_pages_stays_under_the_memory_ceiling(tmp_path):
    path = tmp_path / "백쪽.pdf"
    format_samples.make_pdf(path, pages=PAGES, rng=random.Random(100), markers=10)

    blocks, vmhwm = parse_in_child(path)

    assert blocks > PAGES  # 쪽마다 문단이 여럿 읽혔다
    assert vmhwm < VMHWM_LIMIT_MIB, f"VmHWM {vmhwm} MiB (상한 {VMHWM_LIMIT_MIB} MiB). 쪽 캐시를 비우지 않으면 이 값이 쪽 수에 비례해 큰다."
