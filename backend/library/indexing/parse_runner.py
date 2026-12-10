"""파싱 자식 프로세스를 띄우고 기다린다(부모 쪽, 시스템 아키텍처 5.3·5.9, 확장 D38).

- 새 인터프리터(`python -m library.indexing.parse_child`)를 띄운다. 워커 프로세스를 fork하지 않는다(워커의 Django·DB 연결·메모리를 물려받지 않는다).
- RLIMIT_AS 512 MiB(PARSE_RLIMIT_AS_BYTES)는 자식이 파서 import 전에 건다. 벽시계 60초(PARSE_WALL_CLOCK_SECONDS)를 넘으면 죽인다.
- 워커당 동시 파싱 1개(PARSE_CONCURRENCY_PER_WORKER): 워커가 작업을 하나씩 처리하므로 이 함수는 한 번에 하나만 돈다.
- 기다리는 동안 poll_seconds마다 heartbeat()를 부른다(작업 임대 연장). heartbeat가 예외를 던지면(임대 상실) 자식을 죽이고 그 예외를 올린다.
- 자식 환경에는 DB 비밀번호, 장고 비밀 키, 임베딩 키를 주지 않는다(설정이 import만 되도록 자리 값을 준다). 파서가 뚫려도 비밀이 없다.

실패는 모두 ParseFailed(JobFailure)다:
- 벽시계 초과: PARSE_TIMEOUT(RETRY)
- 설계된 실패(JobFailure를 던진 것): 그 코드 그대로(PDF_PAGE_LIMIT, LOCATOR_MISMATCH 등)
- 그 밖의 모든 예외와 보고 없는 비정상 종료: 예외 종류로 가리지 않는 한 갈래. 메모리 한도 초과(MemoryError이거나 최대 주소 공간이 한도의 80% 이상)면
  PARSE_RESOURCE_LIMIT(REPLACE_FILE), 아니면 PDF는 PDF_CORRUPTED, 다른 형식은 INTERNAL_ERROR다(0단계: lxml은 메모리 부족을 XMLSyntaxError로 던졌다).
"""

import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from library.formats.blocks import Block
from library.formats.chunking import Chunk
from library.formats.errors import JobFailure

logger = logging.getLogger("kh.index")

DEFAULT_TARGET = "library.formats.pipeline:process"
BACKEND_DIR = Path(__file__).resolve().parents[2]
# 최대 주소 공간이 한도의 이 비율을 넘은 채 실패했으면 메모리 한도 초과로 본다.
RESOURCE_LIMIT_RATIO = 0.8
# 자식은 부모의 벽시계(PARSE_WALL_CLOCK_SECONDS)에 이 값을 더한 시간 뒤 스스로 죽는다(SIGALRM). 새 세션이라 부모가 갑자기 사라져도(SIGKILL) 자식이 남지 않게 하는 안전망이다.
ORPHAN_GRACE_SECONDS = 10


@dataclass(frozen=True)
class ParseOutput:
    blocks: list
    html: str
    chunks: list
    vm_hwm_kb: int
    seconds: float


class ParseFailed(JobFailure):
    """파싱 자식 프로세스의 실패. code와 next_action은 작업 실패 코드 표(failures.py)의 값이다."""

    def __init__(self, code, next_action, detail="", vm_hwm_kb=None):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.next_action = next_action
        self.detail = detail
        self.vm_hwm_kb = vm_hwm_kb


def _child_env(extra):
    env = {
        name: os.environ[name]
        for name in ("PATH", "LANG", "LC_ALL", "PYTHONPATH", "PYTHONHASHSEED", "TMPDIR")
        if name in os.environ
    }
    env.update(
        {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            "DJANGO_SETTINGS_MODULE": "config.settings",
            # 설정 파일이 import될 때 읽는 필수 값의 자리 값이다. 자식은 DB에 연결하지 않는다.
            "DJANGO_SECRET_KEY": "parse-child-unused",
            "POSTGRES_DB": "unused",
            "POSTGRES_USER": "unused",
            "POSTGRES_PASSWORD": "unused",
            "POSTGRES_HOST": "unused",
            "POSTGRES_PORT": "5432",
            "KH_ENABLED_FORMATS": ",".join(settings.ENABLED_FORMATS),
        }
    )
    env.update(extra or {})
    return env


def _read_report(result_path):
    try:
        with open(result_path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _failure_from(report, format_name, rlimit_bytes, returncode, stderr):
    detail = (report or {}).get("message") or f"exit {returncode}"
    log_detail = f"{detail} | stderr: {stderr[-1500:]}"
    vm_hwm_kb = (report or {}).get("vm_hwm_kb")
    if report and report.get("status") == "failed":
        return ParseFailed(report["code"], report["next_action"], log_detail, vm_hwm_kb)
    peak_kb = (report or {}).get("vm_peak_kb") or 0
    memory_exceeded = (report or {}).get("error_class") == "MemoryError" or peak_kb * 1024 >= rlimit_bytes * RESOURCE_LIMIT_RATIO
    if memory_exceeded:
        return ParseFailed("PARSE_RESOURCE_LIMIT", "REPLACE_FILE", log_detail, vm_hwm_kb)
    if format_name == "pdf":
        return ParseFailed("PDF_CORRUPTED", "REPLACE_FILE", log_detail, vm_hwm_kb)
    return ParseFailed("INTERNAL_ERROR", "RETRY", log_detail, vm_hwm_kb)


def _output_from(report, seconds):
    blocks = [Block(text=item["text"], locator=item["locator"], tag=item["tag"]) for item in report["blocks"]]
    chunks, offset = [], 0
    for size in report["chunk_sizes"]:
        chunks.append(Chunk(len(chunks), tuple(blocks[offset : offset + size])))
        offset += size
    return ParseOutput(blocks=blocks, html=report["html"], chunks=chunks, vm_hwm_kb=report.get("vm_hwm_kb") or 0, seconds=seconds)


def run_parse(
    format_name,
    path,
    *,
    heartbeat=None,
    rlimit_bytes=None,
    wall_clock_seconds=None,
    poll_seconds=0.25,
    target=DEFAULT_TARGET,
    env_extra=None,
    on_start=None,
):
    """파일 하나를 자식 프로세스에서 처리해 ParseOutput을 돌려주거나 ParseFailed를 던진다.

    target은 자식이 부를 `모듈:함수`(format_name, path) -> Processed다. 기본은 형식 파이프라인이고 시험이 가짜 함수로 바꾼다.
    """
    rlimit = rlimit_bytes or settings.PARSE_RLIMIT_AS_BYTES
    wall_clock = wall_clock_seconds or settings.PARSE_WALL_CLOCK_SECONDS
    with tempfile.TemporaryDirectory(prefix="kh-parse-") as directory:
        result_path = os.path.join(directory, "result.json")
        command = [
            sys.executable, "-m", "library.indexing.parse_child",
            "--format", format_name, "--input", str(path), "--result", result_path, "--rlimit", str(rlimit), "--target", target,
            "--wall-clock", str(int(wall_clock) + ORPHAN_GRACE_SECONDS),
        ]  # fmt: skip
        started = time.monotonic()
        # 새 세션: 터미널의 Ctrl-C(SIGINT)와 프로세스 그룹 신호가 자식에게 닿지 않는다. 종료는 부모가 정하고(heartbeat가 ShutdownRequested를 던지면 자식을 죽이고
        # 작업을 큐로 돌린다) 자식이 신호로 죽어 파싱 실패(PDF_CORRUPTED 등)로 잘못 닫히는 일이 없다.
        process = subprocess.Popen(
            command, cwd=BACKEND_DIR, env=_child_env(env_extra), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            start_new_session=True,
        )  # fmt: skip
        if on_start is not None:
            on_start(process.pid)
        try:
            while True:
                try:
                    _, stderr_bytes = process.communicate(timeout=poll_seconds)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() - started >= wall_clock:
                        raise ParseFailed("PARSE_TIMEOUT", "RETRY", f"벽시계 {wall_clock}초 초과") from None
                    if heartbeat is not None:
                        heartbeat()
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        seconds = time.monotonic() - started
        stderr = stderr_bytes.decode("utf-8", errors="replace")
        report = _read_report(result_path)
    if report is not None and report.get("status") == "ok" and process.returncode == 0:
        return _output_from(report, seconds)
    failure = _failure_from(report, format_name, rlimit, process.returncode, stderr)
    logger.warning("parse failed: code=%s vm_hwm_kb=%s detail=%s", failure.code, failure.vm_hwm_kb, failure.detail)
    raise failure
