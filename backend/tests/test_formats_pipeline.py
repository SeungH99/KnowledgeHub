"""형식별 처리 한 줄: parse -> to_html -> nh3 정화 -> LOCATOR_MISMATCH 검사 -> 청킹(시스템 아키텍처 5.3절 처리 단계).

완료 조건: 형식별 샘플의 locator 집합 = 저장 HTML의 data-loc 집합이고, 어긋나면 실패한다.
"""

import random
from html.parser import HTMLParser

import pytest

from library.formats import consistency, locator, pipeline, registry, sanitize
from tests import format_samples

MD_DOCUMENT = "# 1. 구매 승인\n\n승인 절차 문단.\n\n## 1.1 한도\n\n- 하나\n- 둘\n\n```\ncode\n```\n"
TXT_DOCUMENT = "제1조\n목적\n\n제2조\n범위\n"


@pytest.fixture
def samples(tmp_path):
    pdf_path = tmp_path / "표본.pdf"
    format_samples.make_pdf(pdf_path, pages=6, rng=random.Random(3), markers=3)
    md_path = tmp_path / "표본.md"
    md_path.write_text(MD_DOCUMENT, encoding="utf-8")
    txt_path = tmp_path / "표본.txt"
    txt_path.write_text(TXT_DOCUMENT, encoding="utf-8")
    return {"pdf": pdf_path, "md": md_path, "txt": txt_path}


@pytest.mark.parametrize("name", ["pdf", "md", "txt"])
def test_sample_locator_set_equals_stored_html_data_loc_set(samples, name):
    result = pipeline.process(name, samples[name])

    html_set = {locator.anchor(locator.parse_anchor(v)) for v in consistency.html_anchors(result.html)}
    block_set = {locator.anchor(block.locator) for block in result.blocks}
    assert result.blocks
    assert html_set == block_set
    assert len(consistency.html_anchors(result.html)) == len(result.blocks)


@pytest.mark.parametrize("name", ["pdf", "md", "txt"])
def test_every_locator_has_the_kind_the_registry_declares_for_the_format(samples, name):
    result = pipeline.process(name, samples[name])

    kinds = {block.locator["kind"] for block in result.blocks}
    assert kinds == {registry.ALL_FORMATS[name].locator_kind}


@pytest.mark.parametrize("name", ["pdf", "md", "txt"])
def test_chunks_cover_the_blocks_in_order_with_zero_based_ordinals(samples, name):
    result = pipeline.process(name, samples[name])

    assert [b for chunk in result.chunks for b in chunk.blocks] == result.blocks
    assert [chunk.ordinal for chunk in result.chunks] == list(range(len(result.chunks)))
    for chunk in result.chunks:
        locator.validate_locator(chunk.locator)


def test_a_sanitizer_that_loses_data_loc_fails_the_job_with_locator_mismatch(samples, monkeypatch):
    monkeypatch.setattr(sanitize, "ALLOWED_ATTRIBUTES", {"a": {"href"}})

    with pytest.raises(consistency.LocatorMismatch) as caught:
        pipeline.process("md", samples["md"])

    assert caught.value.code == "LOCATOR_MISMATCH"


def test_a_to_html_that_forgets_a_block_fails_the_job_with_locator_mismatch(samples, monkeypatch):
    from library.formats import txt

    original = txt.to_html
    monkeypatch.setattr(txt, "to_html", lambda blocks: original(blocks[:-1]))

    with pytest.raises(consistency.LocatorMismatch):
        pipeline.process("txt", samples["txt"])


def test_hostile_markdown_comes_out_without_executable_markup(tmp_path):
    path = tmp_path / "악성.md"
    path.write_text(
        '# 제목 <img src=x onerror=alert(1)>\n\n<script>alert(1)</script>\n\n[클릭](javascript:alert(1)) <a href="javascript:alert(2)" onclick="x()">링크</a>\n',
        encoding="utf-8",
    )

    result = pipeline.process("md", path)

    class Collector(HTMLParser):
        def __init__(self):
            super().__init__()
            self.elements = []

        def handle_starttag(self, tag, attrs):
            self.elements.append((tag, [name for name, _ in attrs], [value for _, value in attrs]))

    collector = Collector()
    collector.feed(result.html)

    tags = {tag for tag, _, _ in collector.elements}
    attributes = {name for _, names, _ in collector.elements for name in names}
    values = [value or "" for _, _, vals in collector.elements for value in vals]
    assert tags <= set(sanitize.ALLOWED_TAGS)
    assert attributes <= {"data-loc", "href", "target", "rel"}
    assert not any(value.lower().startswith("javascript:") for value in values)
    assert "<script" not in result.html


def test_a_format_that_is_not_enabled_cannot_be_processed(samples, settings):
    settings.ENABLED_FORMATS = ["pdf"]

    with pytest.raises(pipeline.FormatNotEnabled):
        pipeline.process("md", samples["md"])


def test_every_format_module_of_stage_one_has_parse_and_to_html():
    for name in ("pdf", "md", "txt"):
        module = registry.format_module(name)
        assert callable(module.parse) and callable(module.to_html)


def test_a_format_without_a_module_is_reported_clearly():
    with pytest.raises(NotImplementedError):
        registry.format_module("docx")
