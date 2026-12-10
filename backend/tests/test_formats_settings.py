"""KH_ENABLED_FORMATS 검증: 시작할 때 한 번 하고 요청마다 하지 않는다(소문자 이름, 모르는 이름은 시작 실패)."""

import os
import subprocess
import sys

import pytest
from django.core import checks
from django.core.exceptions import ImproperlyConfigured

from library.formats import names, registry


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("pdf,md,txt", ["pdf", "md", "txt"]),
        ("PDF,MD,TXT", ["pdf", "md", "txt"]),
        (" pdf , Md,,txt ", ["pdf", "md", "txt"]),
        ("pdf,pdf,md", ["pdf", "md"]),
        ("", ["pdf", "md", "txt"]),
        (None, ["pdf", "md", "txt"]),
        ("docx,PDF", ["docx", "pdf"]),
    ],
)
def test_the_environment_value_is_normalized_to_lowercase_names(raw, expected):
    assert names.parse_enabled_formats(raw) == expected


@pytest.mark.parametrize("raw", ["pdf,md,text", "hwp", "pdf;md"])
def test_an_unknown_name_in_the_environment_value_fails(raw):
    with pytest.raises(ImproperlyConfigured):
        names.parse_enabled_formats(raw)


def test_the_registry_defines_exactly_the_names_the_setting_accepts():
    assert tuple(registry.ALL_FORMATS) == names.FORMAT_NAMES


def library_errors():
    return [m for m in checks.run_checks() if m.id.startswith("library.")]


def test_the_system_check_passes_for_the_stage_one_setting(settings):
    settings.ENABLED_FORMATS = ["pdf", "md", "txt"]

    assert library_errors() == []


@pytest.mark.parametrize("value", [["pdf", "md", "text"], ["PDF"], ["pdf", ""], "pdf,md,txt"])
def test_the_system_check_fails_for_unknown_uppercase_or_non_list_values(settings, value):
    settings.ENABLED_FORMATS = value

    assert [m.id for m in library_errors()] == ["library.E001"]


def test_enabled_formats_does_not_validate_per_request(settings):
    # 검증은 시작 때(설정 읽기와 시스템 검사) 하므로 요청 경로의 함수는 모르는 이름을 조용히 걸러 낼 뿐이다.
    settings.ENABLED_FORMATS = ["pdf", "hwp"]

    assert [f.name for f in registry.enabled_formats()] == ["pdf"]


def settings_in_fresh_process(value):
    env = {**os.environ, "KH_ENABLED_FORMATS": value, "DJANGO_SETTINGS_MODULE": "config.settings", "PYTHONPATH": os.getcwd()}
    return subprocess.run(
        [sys.executable, "-c", "from django.conf import settings; print(settings.ENABLED_FORMATS)"],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )


def test_uppercase_environment_value_starts_the_process_with_lowercase_names():
    result = settings_in_fresh_process("PDF,MD,TXT")

    assert result.returncode == 0, result.stderr[-500:]
    assert result.stdout.strip() == "['pdf', 'md', 'txt']"


def test_an_unknown_name_in_the_environment_stops_the_process_at_startup():
    result = settings_in_fresh_process("pdf,md,text")

    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "text" in result.stderr
