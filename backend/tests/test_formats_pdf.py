"""PDF 형식 모듈(library/formats/pdf.py, pdfplumber). 줄을 세로 간격으로 문단으로 묶고 위치는 쪽 + 쪽 안 문단 순번 + bbox다."""

import gc
import random
import re
import weakref

import pdfplumber.page
import pytest
from django.conf import settings

from library.formats import consistency, errors, locator, pdf, sanitize
from tests import format_samples

PAGE_WIDTH, PAGE_HEIGHT = 595.28, 841.89


@pytest.fixture
def simple_pdf(tmp_path):
    path = tmp_path / "규정.pdf"
    format_samples.make_simple_pdf(
        path,
        [
            ["제1조 목적\n이 규정은 구매 절차를 정한다.", "제2조 적용 범위\n전 부서에 적용한다."],
            [],
            ["제3조 승인\n팀장이 승인한다."],
        ],
    )
    return path


def test_each_paragraph_is_a_block_with_page_and_paragraph_number(simple_pdf):
    blocks = pdf.parse(simple_pdf)

    assert [(b.text, b.locator["page"], b.locator["para"]) for b in blocks] == [
        ("제1조 목적 이 규정은 구매 절차를 정한다.", 1, 1),
        ("제2조 적용 범위 전 부서에 적용한다.", 1, 2),
        ("제3조 승인 팀장이 승인한다.", 3, 1),
    ]


def test_a_page_without_text_has_no_block_and_page_numbers_are_the_pdf_page_numbers(simple_pdf):
    pages = {b.locator["page"] for b in pdf.parse(simple_pdf)}

    assert pages == {1, 3}


def test_every_locator_is_a_valid_unique_page_locator_with_a_bbox_inside_the_page(simple_pdf):
    blocks = pdf.parse(simple_pdf)

    for block in blocks:
        locator.validate_locator(block.locator)
        assert block.locator["kind"] == "page"
        bbox = block.locator["bbox"]
        assert 0 <= bbox["x0"] < bbox["x1"] <= PAGE_WIDTH
        assert 0 <= bbox["y0"] < bbox["y1"] <= PAGE_HEIGHT
    assert len({locator.anchor(b.locator) for b in blocks}) == len(blocks)


def test_bbox_is_top_origin_so_later_paragraphs_are_lower_on_the_page(simple_pdf):
    first, second = pdf.parse(simple_pdf)[:2]

    assert first.locator["bbox"]["y1"] < second.locator["bbox"]["y0"]


def test_a_pdf_without_any_text_has_no_blocks(tmp_path):
    path = tmp_path / "빈.pdf"
    format_samples.make_simple_pdf(path, [[], []])

    assert pdf.parse(path) == []


def test_to_html_draws_paragraphs_with_data_loc_and_survives_sanitizing(simple_pdf):
    blocks = pdf.parse(simple_pdf)

    html = pdf.to_html(blocks)

    assert html.count("<p data-loc=") == len(blocks)
    consistency.check_locators_match(blocks, sanitize.sanitize_html(html))


def test_pdf_locator_accuracy_on_synthetic_samples_is_ten_of_ten(tmp_path):
    """0단계 기준(PDF 위치 정확도 10/10)의 재현: 심은 마커 10개가 정답 쪽·문단 순번의 블록에 있고 bbox가 마커 줄을 포함한다."""
    path = tmp_path / "합성.pdf"
    truth = format_samples.make_pdf(path, pages=30, rng=random.Random(2026), markers=10)
    assert len(truth) == 10

    blocks = pdf.parse(path)

    found = {}
    for block in blocks:
        for marker_id in set(re.findall(r"마커-\d{4}", block.text)):
            found.setdefault(marker_id, []).append(block.locator)
    correct = 0
    for expected in truth:
        for got in found.get(expected["id"], []):
            bbox = got["bbox"]
            if (
                got["page"] == expected["page"]
                and got["para"] == expected["para"]
                and bbox["y0"] - 1 <= expected["y_mid_top"] <= bbox["y1"] + 1
            ):
                correct += 1
                break
    assert correct == 10


def test_page_objects_are_released_after_each_page(tmp_path, monkeypatch):
    """pdfplumber는 처리한 쪽 객체를 버려야 메모리가 쪽 수에 비례해 늘지 않는다(0단계 측정 기록 2절 구현 규칙).

    쪽마다 extract_text_lines가 불릴 때 앞선 쪽 객체가 아직 살아 있는 수를 센다. 버리지 않으면 그 수가 쪽 수만큼 자란다.
    """
    path = tmp_path / "열쪽.pdf"
    format_samples.make_pdf(path, pages=12, rng=random.Random(5), markers=2)
    original = pdfplumber.page.Page.extract_text_lines
    seen, alive_counts = [], []

    def spy(self, *args, **kwargs):
        gc.collect()
        alive_counts.append(sum(1 for ref in seen if ref() is not None))
        seen.append(weakref.ref(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pdfplumber.page.Page, "extract_text_lines", spy)

    pdf.parse(path)

    assert len(alive_counts) == 12
    assert max(alive_counts) <= 1, f"앞선 쪽 객체가 살아 있다: {alive_counts}"


def count_parsed_pages(monkeypatch):
    original = pdfplumber.page.Page.extract_text_lines
    calls = []

    def spy(self, *args, **kwargs):
        calls.append(self.page_number)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pdfplumber.page.Page, "extract_text_lines", spy)
    return calls


def test_a_pdf_over_the_page_limit_fails_with_pdf_page_limit_before_any_page_is_parsed(tmp_path, monkeypatch):
    path = tmp_path / "백한쪽.pdf"
    format_samples.make_simple_pdf(path, [["쪽 글자"]] * (settings.PDF_MAX_PAGES + 1))
    calls = count_parsed_pages(monkeypatch)

    with pytest.raises(errors.PdfPageLimitExceeded) as caught:
        pdf.parse(path)

    assert caught.value.code == "PDF_PAGE_LIMIT"
    assert caught.value.next_action == "REPLACE_FILE"
    assert calls == []


def test_a_pdf_at_exactly_the_page_limit_is_parsed_in_full(tmp_path, monkeypatch):
    path = tmp_path / "백쪽.pdf"
    format_samples.make_simple_pdf(path, [["쪽 글자"]] * settings.PDF_MAX_PAGES)
    calls = count_parsed_pages(monkeypatch)

    blocks = pdf.parse(path)

    assert len(calls) == settings.PDF_MAX_PAGES
    assert len(blocks) == settings.PDF_MAX_PAGES


def test_the_page_limit_follows_the_setting(tmp_path, settings):
    settings.PDF_MAX_PAGES = 2
    path = tmp_path / "세쪽.pdf"
    format_samples.make_simple_pdf(path, [["가"], ["나"], ["다"]])

    with pytest.raises(errors.PdfPageLimitExceeded):
        pdf.parse(path)


def test_the_page_limit_failure_also_stops_the_pipeline(tmp_path, settings):
    from library.formats import pipeline

    settings.PDF_MAX_PAGES = 1
    path = tmp_path / "두쪽.pdf"
    format_samples.make_simple_pdf(path, [["가"], ["나"]])

    with pytest.raises(errors.PdfPageLimitExceeded):
        pipeline.process("pdf", path)
