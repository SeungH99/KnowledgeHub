"""파싱 자식 프로세스(시스템 아키텍처 5.3·5.9, 0단계 측정 기록 2절, 확장 D38).

실제 자식 프로세스를 띄워 확인한다(모의 없음). RLIMIT_AS는 파서를 불러오기 전에 걸고, 벽시계 한도를 넘으면 죽이고, 어떤 예외든 한 갈래로 닫고,
자식이 /proc/self/status의 VmHWM을 직접 보고한다. Linux 컨테이너에서만 의미가 있다.
"""

import ast
import os
import pathlib
import time

import pytest

from library.formats.errors import JobFailure
from library.indexing import parse_runner
from library.indexing.parse_runner import ParseFailed, run_parse
from tests import format_samples

pytestmark = pytest.mark.skipif(not os.path.exists("/proc/self/status"), reason="Linux /proc 필요")

MIB = 1024 * 1024
TARGET = "tests.parse_targets:"


def write(tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return str(path)


def run_fake(function, tmp_path, format_name="md", **options):
    return run_parse(format_name, write(tmp_path, "입력.md", "# 가상\n본문"), target=TARGET + function, **options)


def failure_of(function, tmp_path, format_name="md", **options):
    with pytest.raises(ParseFailed) as caught:
        run_fake(function, tmp_path, format_name, **options)
    return caught.value


# --- 정상 경로: 실제 파이프라인 ---


def test_markdown_comes_back_as_blocks_html_and_chunks(tmp_path):
    path = write(tmp_path, "규정.md", "# 출장비 규정\n\n정산은 매월 말일까지 한다.\n\n## 증빙\n\n영수증을 첨부한다.\n")

    result = run_parse("md", path)

    assert [block.text for block in result.blocks] == ["출장비 규정", "정산은 매월 말일까지 한다.", "증빙", "영수증을 첨부한다."]
    assert result.html.count("data-loc=") == 4
    assert [len(chunk.blocks) for chunk in result.chunks] == [4]
    assert result.chunks[0].blocks[0] is result.blocks[0]
    assert result.vm_hwm_kb > 0


def test_text_and_pdf_go_through_the_same_path(tmp_path):
    text_path = write(tmp_path, "공지.txt", "첫 문단입니다.\n\n둘째 문단입니다.\n")
    pdf_path = tmp_path / "가상.pdf"
    format_samples.make_pdf(pdf_path, pages=2, markers=2)

    assert [block.locator["kind"] for block in run_parse("txt", text_path).blocks] == ["line", "line"]
    pdf_result = run_parse("pdf", str(pdf_path))
    assert {block.locator["kind"] for block in pdf_result.blocks} == {"page"}
    assert pdf_result.chunks


def test_the_child_reports_its_own_peak_memory(tmp_path):
    result = run_fake("sleep_briefly", tmp_path)

    # Django와 형식 모듈을 불러온 자식은 수십 MiB를 쓴다. 한도(512 MiB) 안이어야 한다.
    assert 10 * 1024 < result.vm_hwm_kb < 512 * 1024


# --- 한도 ---


def test_the_address_space_limit_is_set_to_the_configured_bytes(tmp_path):
    result = run_fake("report_environment", tmp_path, rlimit_bytes=300 * MIB)

    assert f"rlimit={300 * MIB}" in result.blocks[0].text


def test_the_limit_is_in_force_before_the_parser_side_modules_are_imported(tmp_path):
    # tests.parse_targets는 자식이 한도를 건 뒤에 불러온다. 이 모듈을 불러오는 중의 큰 할당이 막히면 한도가 import보다 먼저 걸린 것이다.
    failure = failure_of("sleep_briefly", tmp_path, env_extra={"KH_TEST_IMPORT_BOMB": "700"})

    assert failure.code == "PARSE_RESOURCE_LIMIT"


def test_the_child_entry_sets_the_limit_before_it_imports_anything_heavy():
    source = pathlib.Path(parse_runner.__file__).with_name("parse_child.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    top_level_imports = {
        alias.name.split(".")[0]
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [ast.alias(name=node.module or "")])
    }

    assert top_level_imports <= {"argparse", "json", "os", "resource", "signal", "sys", "importlib", "traceback"}
    main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
    steps = sorted(
        (node.lineno, ast.unparse(node)) for node in ast.walk(main) if isinstance(node, (ast.Call, ast.Import, ast.ImportFrom))
    )
    first_limit = next(line for line, text in steps if "setrlimit" in text)
    first_heavy = next(line for line, text in steps if "django" in text or "import_module" in text)
    assert first_limit < first_heavy


def test_exceeding_the_wall_clock_kills_the_child_and_reports_a_timeout(tmp_path):
    started = time.monotonic()
    pids = []

    failure = failure_of("sleep_forever", tmp_path, wall_clock_seconds=1, poll_seconds=0.1, on_start=pids.append)

    assert time.monotonic() - started < 6
    assert (failure.code, failure.next_action) == ("PARSE_TIMEOUT", "RETRY")
    assert not os.path.exists(f"/proc/{pids[-1]}")


def test_memory_over_the_limit_fails_only_that_parse_as_a_resource_limit(tmp_path):
    failure = failure_of("allocate_until_memory_error", tmp_path)

    assert (failure.code, failure.next_action) == ("PARSE_RESOURCE_LIMIT", "REPLACE_FILE")
    # 같은 프로세스가 곧바로 다음 파일을 문제없이 처리한다.
    assert run_parse("txt", write(tmp_path, "다음.txt", "다음 파일")).blocks


def test_a_quiet_exception_after_using_most_of_the_memory_is_still_a_resource_limit(tmp_path):
    # lxml은 메모리 부족을 XMLSyntaxError로 던졌다(0단계 측정 기록). 예외 종류가 아니라 메모리 사용량으로 가른다.
    failure = failure_of("allocate_then_raise_value_error", tmp_path)

    assert failure.code == "PARSE_RESOURCE_LIMIT"


# --- 예외 종류 무관 한 갈래 ---


@pytest.mark.parametrize("function", ["raise_value_error", "raise_key_error", "raise_zero_division", "exit_without_report"])
def test_every_other_failure_takes_the_same_single_branch(function, tmp_path):
    failure = failure_of(function, tmp_path, format_name="pdf")

    assert (failure.code, failure.next_action) == ("PDF_CORRUPTED", "REPLACE_FILE")


def test_the_single_branch_for_a_non_pdf_format_is_the_internal_error_code(tmp_path):
    failure = failure_of("raise_value_error", tmp_path, format_name="md")

    assert (failure.code, failure.next_action) == ("INTERNAL_ERROR", "RETRY")


def test_a_designed_job_failure_keeps_its_own_code(tmp_path):
    failure = failure_of("raise_page_limit", tmp_path, format_name="pdf")

    assert (failure.code, failure.next_action) == ("PDF_PAGE_LIMIT", "REPLACE_FILE")
    assert isinstance(failure, JobFailure)


def test_a_failure_keeps_the_children_peak_memory_for_the_log(tmp_path):
    failure = failure_of("raise_value_error", tmp_path)

    assert failure.vm_hwm_kb and failure.vm_hwm_kb > 0


# --- 부모와의 약속 ---


def test_the_heartbeat_runs_while_the_parent_waits(tmp_path):
    beats = []

    run_fake("sleep_briefly", tmp_path, heartbeat=lambda: beats.append(1), poll_seconds=0.1)

    assert len(beats) >= 4


def test_a_heartbeat_that_raises_kills_the_child_and_propagates(tmp_path):
    class LeaseGone(Exception):
        pass

    def heartbeat():
        raise LeaseGone

    pids = []
    with pytest.raises(LeaseGone):
        run_fake("sleep_forever", tmp_path, heartbeat=heartbeat, poll_seconds=0.1, on_start=pids.append)

    assert not os.path.exists(f"/proc/{pids[-1]}")


def test_the_child_does_not_inherit_database_or_provider_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("VOYAGE_API_KEY", "voyage-secret-for-test")
    monkeypatch.setenv("POSTGRES_PASSWORD", "postgres-secret-for-test")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "django-secret-for-test")

    text = run_fake("report_environment", tmp_path).blocks[0].text

    for secret in ("voyage-secret-for-test", "postgres-secret-for-test", "django-secret-for-test"):
        assert secret not in text
    assert "KH_ENABLED_FORMATS=" in text
