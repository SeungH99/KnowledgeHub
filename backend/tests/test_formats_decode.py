"""텍스트 디코딩(library/formats/blocks.py decode_text). UTF-8이 대부분 맞으면 UTF-8, 아니면 CP949다."""

import pytest

from library.formats.blocks import decode_text

SENTENCE = "구매 승인 절차는 팀장 승인 후 처리된다. 증빙 서류를 첨부하여 접수한다.\n"


def utf8_document(size=20 * 1024):
    text = SENTENCE * (size // len(SENTENCE.encode("utf-8")) + 1)
    return text, text.encode("utf-8")


def test_a_single_stray_byte_in_a_big_utf8_file_does_not_turn_the_rest_into_mojibake():
    text, raw = utf8_document()
    raw = bytearray(raw)
    raw[15000] = 0xFF  # 한글 3바이트 문자 한가운데든 줄 끝이든 어느 쪽이어도 UTF-8로 읽어야 한다

    decoded = decode_text(bytes(raw))

    assert decoded.count("�") >= 1
    assert decoded.count("�") <= 3
    assert decoded.count("구매 승인 절차는 팀장 승인 후 처리된다.") >= len(text) // len(SENTENCE) - 3
    assert "\x00" not in decoded


def test_a_real_cp949_file_is_still_decoded_as_cp949():
    text = SENTENCE * 400
    assert decode_text(text.encode("cp949")) == text


def test_a_cp949_file_with_little_korean_among_ascii_is_still_cp949():
    text = "item list " * 300 + "구매 규정\n"

    assert decode_text(text.encode("cp949")) == text


def test_utf8_bom_is_removed_and_a_stray_byte_after_it_still_means_utf8():
    raw = b"\xef\xbb\xbf" + SENTENCE.encode("utf-8") * 50 + b"\xff"

    decoded = decode_text(raw)

    assert not decoded.startswith("﻿")
    assert decoded.startswith("구매 승인")
    assert decoded.endswith("�")


def test_clean_utf8_with_bom_is_unchanged_apart_from_the_bom():
    assert decode_text(b"\xef\xbb\xbf" + "제목".encode("utf-8")) == "제목"


def test_binary_junk_that_is_neither_does_not_raise():
    assert isinstance(decode_text(bytes(range(128, 256)) * 4), str)


@pytest.mark.parametrize("raw", [b"", b"plain ascii"])
def test_ascii_and_empty_pass_through(raw):
    assert decode_text(raw) == raw.decode("ascii")
