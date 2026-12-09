"""형식 레지스트리(library/formats/registry.py). 정본은 시스템 아키텍처 2.1절 형식 표와 5.9절 크기 상한이다."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from library.formats import locator, registry

EIGHT = ["pdf", "docx", "pptx", "xlsx", "csv", "md", "html", "txt"]


def test_registry_defines_the_eight_formats():
    assert sorted(registry.ALL_FORMATS) == sorted(EIGHT)


def test_stage_one_exposes_pdf_md_txt_by_default(settings):
    assert [f.name for f in registry.enabled_formats()] == ["pdf", "md", "txt"]


def test_formats_follow_the_architecture_table():
    table = {
        "pdf": ([".pdf"], "page"),
        "md": ([".md"], "heading"),
        "txt": ([".txt"], "line"),
        "docx": ([".docx"], "heading"),
        "html": ([".html"], "heading"),
        "xlsx": ([".xlsx"], "sheet_range"),
        "csv": ([".csv"], "sheet_range"),
        "pptx": ([".pptx"], "slide"),
    }
    for name, (extensions, kind) in table.items():
        definition = registry.ALL_FORMATS[name]
        assert list(definition.extensions) == extensions
        assert definition.locator_kind == kind


def test_every_format_uses_a_known_locator_kind_and_the_five_kinds_are_all_used():
    kinds = {definition.locator_kind for definition in registry.ALL_FORMATS.values()}

    assert kinds == set(locator.LOCATOR_KINDS)


def test_enabled_formats_can_be_widened_by_deployment_setting(settings):
    settings.ENABLED_FORMATS = EIGHT

    assert sorted(f.name for f in registry.enabled_formats()) == sorted(EIGHT)


def test_enabled_formats_keep_registry_order_not_setting_order(settings):
    settings.ENABLED_FORMATS = ["txt", "pdf"]

    assert [f.name for f in registry.enabled_formats()] == ["pdf", "txt"]


def test_unknown_format_in_the_setting_is_a_configuration_error(settings):
    settings.ENABLED_FORMATS = ["pdf", "hwp"]

    with pytest.raises(ImproperlyConfigured):
        registry.enabled_formats()


def test_max_bytes_comes_from_the_processing_limits(settings):
    assert registry.max_bytes("pdf") == 25 * 1024 * 1024
    assert registry.max_bytes("md") == 2 * 1024 * 1024


def test_a_disabled_format_is_not_found_by_extension(settings):
    assert registry.by_extension("report.docx") is None
    assert registry.by_extension("report.PDF").name == "pdf"


def test_chunk_scope_is_page_only_for_pdf():
    assert registry.ALL_FORMATS["pdf"].chunk_scope == "page"
    assert all(d.chunk_scope == "document" for n, d in registry.ALL_FORMATS.items() if n != "pdf")
