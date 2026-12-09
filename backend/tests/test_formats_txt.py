"""텍스트 형식 모듈(library/formats/txt.py). 빈 줄로 나눈 문단이 블록이고 위치는 줄 범위(line)다."""

import pytest

from library.formats import locator, txt
from library.formats.blocks import Block


def parse_bytes(tmp_path, raw):
    path = tmp_path / "문서.txt"
    path.write_bytes(raw)
    return txt.parse(path)


def line(start, end):
    return {"kind": "line", "start": start, "end": end}


def test_paragraphs_separated_by_blank_lines_become_blocks_with_line_ranges(tmp_path):
    raw = "제1조 목적\n이 규정은 구매 절차를 정한다.\n\n제2조 적용 범위\n전 부서에 적용한다.\n".encode()

    blocks = parse_bytes(tmp_path, raw)

    assert blocks == [
        Block("제1조 목적\n이 규정은 구매 절차를 정한다.", line(1, 2)),
        Block("제2조 적용 범위\n전 부서에 적용한다.", line(4, 5)),
    ]


def test_many_blank_lines_and_surrounding_blank_lines_are_skipped(tmp_path):
    blocks = parse_bytes(tmp_path, "\n\n첫째\n\n\n\n둘째\n\n".encode())

    assert [(b.text, b.locator) for b in blocks] == [("첫째", line(3, 3)), ("둘째", line(7, 7))]


def test_whitespace_only_lines_count_as_blank_and_lines_are_stripped(tmp_path):
    blocks = parse_bytes(tmp_path, "  앞 공백  \n  \t \n뒤\n".encode())

    assert [(b.text, b.locator) for b in blocks] == [("앞 공백", line(1, 1)), ("뒤", line(3, 3))]


def test_crlf_and_cr_line_endings_number_lines_the_same_way(tmp_path):
    assert parse_bytes(tmp_path, "가\r\n나\r\n\r\n다".encode()) == parse_bytes(tmp_path, "가\n나\n\n다".encode())
    assert parse_bytes(tmp_path, "가\r나\r\r다".encode()) == parse_bytes(tmp_path, "가\n나\n\n다".encode())


def test_utf8_bom_is_dropped(tmp_path):
    blocks = parse_bytes(tmp_path, b"\xef\xbb\xbf" + "제목".encode())

    assert blocks[0].text == "제목"


def test_cp949_text_is_read(tmp_path):
    blocks = parse_bytes(tmp_path, "구매 규정".encode("cp949"))

    assert blocks[0].text == "구매 규정"


def test_empty_and_blank_files_have_no_blocks(tmp_path):
    assert parse_bytes(tmp_path, b"") == []
    assert parse_bytes(tmp_path, b"\n  \n\n") == []


def test_every_locator_is_a_valid_unique_line_locator(tmp_path):
    blocks = parse_bytes(tmp_path, "가\n\n나\n다\n\n라".encode())

    for block in blocks:
        locator.validate_locator(block.locator)
    assert len({locator.anchor(b.locator) for b in blocks}) == len(blocks)


def test_to_html_draws_one_data_loc_element_per_block_and_escapes_text():
    blocks = [Block("<script>x</script> & 줄1\n줄2", line(1, 2)), Block("둘째", line(4, 4))]

    html = txt.to_html(blocks)

    assert html.count("data-loc=") == 2
    assert "<script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt; &amp; 줄1<br>줄2" in html
    assert html.startswith("<p ")


def test_to_html_of_no_blocks_is_empty():
    assert txt.to_html([]) == ""
