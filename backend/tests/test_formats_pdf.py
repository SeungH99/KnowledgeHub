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

    쪽마다 extract_words가 불릴 때 앞선 쪽 객체가 아직 살아 있는 수를 센다. 버리지 않으면 그 수가 쪽 수만큼 자란다.
    """
    path = tmp_path / "열쪽.pdf"
    format_samples.make_pdf(path, pages=12, rng=random.Random(5), markers=2)
    original = pdfplumber.page.Page.extract_words
    seen, alive_counts = [], []

    def spy(self, *args, **kwargs):
        gc.collect()
        alive_counts.append(sum(1 for ref in seen if ref() is not None))
        seen.append(weakref.ref(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pdfplumber.page.Page, "extract_words", spy)

    pdf.parse(path)

    assert len(alive_counts) == 12
    assert max(alive_counts) <= 1, f"앞선 쪽 객체가 살아 있다: {alive_counts}"


def count_parsed_pages(monkeypatch):
    original = pdfplumber.page.Page.extract_words
    calls = []

    def spy(self, *args, **kwargs):
        calls.append(self.page_number)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pdfplumber.page.Page, "extract_words", spy)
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


LEFT = ["가나 다라 마바 사아 자차 카타 파하 거너 더러 머버 서어 저처 커터 퍼허 고노 도로 모보", "소오 조초 코토 포호 구누 두루 무부 수우 주추 쿠투 푸후"]
RIGHT = ["그느 드르 므브 스으 즈츠 크트 프흐 기니 디리 미비 시이 지치 키티 피히 개내 대래 매배", "새애 재채 캐태 패해 게네 데레 메베 세에 제체 케테 페헤"]
GUTTER = 300  # 왼쪽 단은 x1 <= 276, 오른쪽 단은 x0 >= 320이다


def test_two_columns_become_separate_paragraphs_read_left_column_first(tmp_path):
    path = tmp_path / "이단.pdf"
    format_samples.make_columns_pdf(path, [LEFT, RIGHT])

    blocks = pdf.parse(path)

    assert [b.text.split(" ")[0] for b in blocks] == ["가나", "소오", "그느", "새애"]
    assert [b.locator["para"] for b in blocks] == [1, 2, 3, 4]
    for block, in_left in zip(blocks, [True, True, False, False]):
        bbox = block.locator["bbox"]
        if in_left:
            assert bbox["x1"] < GUTTER
        else:
            assert bbox["x0"] > GUTTER
    for block, source in zip(blocks, LEFT + RIGHT):
        assert block.text == source  # 단 사이 글자가 한 문단에 섞이지 않았다


def test_a_full_width_title_comes_first_then_the_left_column_then_the_right(tmp_path):
    path = tmp_path / "제목이단.pdf"
    format_samples.make_columns_pdf(path, [LEFT, RIGHT], title="제1장 구매 규정 전체 제목입니다 이 줄은 두 단을 가로지른다 그래서 쪽 너비 전체를 쓴다")

    blocks = pdf.parse(path)

    assert [b.text.split(" ")[0] for b in blocks] == ["제1장", "가나", "소오", "그느", "새애"]
    title = blocks[0].locator["bbox"]
    assert title["x0"] < GUTTER < title["x1"]


def test_a_single_column_page_with_short_last_lines_keeps_whole_paragraphs(tmp_path):
    path = tmp_path / "한단.pdf"
    long_line = "가나 " * 30
    format_samples.make_simple_pdf(path, [[long_line.strip() + "\n짧은 끝줄", long_line.strip() + "\n또 짧은 끝"]])

    blocks = pdf.parse(path)

    assert len(blocks) == 2
    assert blocks[0].text.endswith("짧은 끝줄") and blocks[1].text.endswith("또 짧은 끝")


def test_a_left_aligned_short_line_after_a_centered_heading_is_not_taken_for_a_column(tmp_path):
    from reportlab.pdfgen import canvas as rl_canvas

    path = tmp_path / "머리말.pdf"
    # 가운데 정렬 제목(x 230~)과 왼쪽 정렬 짧은 줄(x 56~)은 세로로 겹치지 않으므로 두 단이 아니고 위에서 아래로 읽는다.
    sheet = rl_canvas.Canvas(str(path), pagesize=(595.28, 841.89))
    sheet.setFont(format_samples.FONT, 10)
    sheet.drawString(230, 780, "가운데 제목")
    sheet.drawString(56, 700, "왼쪽 짧은 줄")
    sheet.drawString(230, 620, "다시 가운데 줄")
    sheet.showPage()
    sheet.save()

    # 이 시험은 오검출을 막는 보호용이다(이전 구현에서도 통과한다).
    assert " ".join(b.text for b in pdf.parse(path)) == "가운데 제목 왼쪽 짧은 줄 다시 가운데 줄"
