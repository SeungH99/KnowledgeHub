"""파싱 자식 프로세스 시험이 `--target tests.parse_targets:<함수>`로 부르는 가짜 처리 함수. 자식 프로세스 안에서만 돈다(한도가 걸린 뒤 불러온다).

모듈을 불러오는 순간의 동작(IMPORT_BOMB)은 환경 변수로 켠다. 실제 파서가 import할 때 메모리를 쓰는 경우를 흉내 낸다.
"""

import os
import resource
import time

from library.formats import pipeline
from library.formats.blocks import Block
from library.formats.errors import PdfPageLimitExceeded

MIB = 1024 * 1024

if os.environ.get("KH_TEST_IMPORT_BOMB"):
    _bomb = bytearray(int(os.environ["KH_TEST_IMPORT_BOMB"]) * MIB)


def _processed(text):
    blocks = [Block(text, {"kind": "line", "start": 1, "end": 1})]
    return pipeline.Processed(blocks=blocks, html=f'<p data-loc="line:1-1">{text}</p>', chunks=[])


def report_environment(format_name, path):
    """자식이 보는 rlimit과 환경 변수를 글로 돌려준다."""
    soft, _ = resource.getrlimit(resource.RLIMIT_AS)
    return _processed(f"rlimit={soft};env={';'.join(f'{name}={value}' for name, value in sorted(os.environ.items()))}")


def sleep_forever(format_name, path):
    time.sleep(3600)


def sleep_briefly(format_name, path):
    time.sleep(0.8)
    return _processed("끝")


def allocate_until_memory_error(format_name, path):
    held = []
    while True:
        held.append(bytearray(16 * MIB))


def _vm_size_bytes():
    for line in open("/proc/self/status"):
        if line.startswith("VmSize:"):
            return int(line.split()[1]) * 1024


def allocate_then_raise_value_error(format_name, path):
    """주소 공간을 한도의 85%까지 쓰고 메모리와 무관한 예외로 끝난다."""
    limit, _ = resource.getrlimit(resource.RLIMIT_AS)
    held = []
    while _vm_size_bytes() < limit * 0.85:
        held.append(bytearray(MIB))
    raise ValueError(f"조용한 실패 {len(held)}")


def raise_value_error(format_name, path):
    raise ValueError("가상 손상")


def raise_key_error(format_name, path):
    raise KeyError("가상 손상")


def raise_zero_division(format_name, path):
    return 1 / 0


def raise_page_limit(format_name, path):
    raise PdfPageLimitExceeded("PDF 쪽 수가 한도를 넘었습니다.")


def exit_without_report(format_name, path):
    os._exit(7)


def report_process_group(format_name, path):
    """자식의 프로세스 그룹과 세션 번호를 글로 돌려준다."""
    return _processed(f"pgid={os.getpgid(0)};sid={os.getsid(0)}")
