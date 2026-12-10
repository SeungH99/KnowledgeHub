"""확장자 + 매직 바이트 검사(시스템 아키텍처 2.1절, API 명세서 9절 415 두 코드). 둘 다 맞아야 통과한다."""

import pytest

from config.api_exceptions import ProblemError
from library.formats import sniff

PDF_HEAD = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\x00<<>>"
ZIP_HEAD = b"PK\x03\x04\x14\x00\x00\x00"
KOREAN_UTF8 = "구매 승인 규정\n제1조".encode("utf-8")
KOREAN_CP949 = "구매 승인 규정\n제1조".encode("cp949")


def rejected(filename, head):
    with pytest.raises(ProblemError) as caught:
        sniff.detect_format(filename, head)
    return caught.value


@pytest.mark.parametrize(
    "filename, head, name",
    [
        ("규정.pdf", PDF_HEAD, "pdf"),
        ("규정.PDF", PDF_HEAD, "pdf"),
        ("매뉴얼.md", KOREAN_UTF8, "md"),
        ("매뉴얼.txt", KOREAN_UTF8, "txt"),
        ("매뉴얼.txt", KOREAN_CP949, "txt"),
        ("빈 파일.txt", b"", "txt"),
        ("폴더/하위/매뉴얼.md", b"# title\n", "md"),
    ],
)
def test_extension_and_magic_both_match_passes(filename, head, name):
    assert sniff.detect_format(filename, head).name == name


def test_utf8_character_cut_at_the_end_of_the_head_still_passes():
    cut = KOREAN_UTF8[:-1]

    assert sniff.detect_format("a.txt", cut).name == "txt"


def test_pdf_extension_without_pdf_signature_is_pdf_unsupported_type():
    error = rejected("가짜.pdf", KOREAN_UTF8)

    assert error.problem_code == "PDF_UNSUPPORTED_TYPE"
    assert error.extra == {"next_action": "REPLACE_FILE"}


def test_pdf_signature_under_a_text_extension_is_rejected():
    assert rejected("가짜.txt", PDF_HEAD).problem_code == "FILE_UNSUPPORTED_TYPE"


def test_zip_signature_under_a_text_extension_is_rejected():
    assert rejected("가짜.md", ZIP_HEAD).problem_code == "FILE_UNSUPPORTED_TYPE"


def test_binary_content_under_a_text_extension_is_rejected():
    assert rejected("가짜.txt", b"abc\x00def").problem_code == "FILE_UNSUPPORTED_TYPE"


def test_text_that_is_neither_utf8_nor_cp949_is_rejected():
    assert rejected("가짜.md", b"\xff\xfe\xfd\xfc\xfb").problem_code == "FILE_UNSUPPORTED_TYPE"


def test_utf16_text_is_rejected_because_it_contains_nul_bytes():
    assert rejected("a.txt", "제목".encode("utf-16")).problem_code == "FILE_UNSUPPORTED_TYPE"


@pytest.mark.parametrize("filename", ["메모.hwp", "사진.png", "스캔.tiff", "확장자없음", "점으로끝남.", ".txt.exe"])
def test_extension_outside_the_registered_formats_is_rejected(filename):
    error = rejected(filename, KOREAN_UTF8)

    assert error.problem_code == "FILE_UNSUPPORTED_TYPE"
    assert error.extra == {"next_action": "REPLACE_FILE"}


def test_a_registered_format_that_this_deployment_has_not_enabled_is_rejected():
    assert rejected("규정.docx", ZIP_HEAD).problem_code == "FILE_UNSUPPORTED_TYPE"


def test_enabling_docx_accepts_zip_signature_and_rejects_text_content(settings):
    settings.ENABLED_FORMATS = ["pdf", "docx"]

    assert sniff.detect_format("규정.docx", ZIP_HEAD).name == "docx"
    assert rejected("규정.docx", KOREAN_UTF8).problem_code == "FILE_UNSUPPORTED_TYPE"


def test_head_size_is_bounded():
    assert 4 <= sniff.HEAD_BYTES <= 64 * 1024


@pytest.mark.parametrize("prefix", [b"\r\n", b"\xef\xbb\xbf", b" " * 100, b"junk\n"])
def test_pdf_signature_is_accepted_anywhere_in_the_first_1024_bytes(prefix):
    assert sniff.detect_format("규정.pdf", prefix + PDF_HEAD).name == "pdf"


def test_pdf_signature_after_the_first_1024_bytes_is_rejected():
    assert rejected("규정.pdf", b"x" * 1024 + PDF_HEAD).problem_code == "PDF_UNSUPPORTED_TYPE"


def test_pdf_signature_ending_exactly_at_the_window_edge():
    assert sniff.detect_format("규정.pdf", b"x" * 1019 + b"%PDF-").name == "pdf"
    assert rejected("규정.pdf", b"x" * 1020 + b"%PDF-").problem_code == "PDF_UNSUPPORTED_TYPE"


def test_zip_formats_still_need_the_signature_at_offset_zero(settings):
    settings.ENABLED_FORMATS = ["docx"]

    assert rejected("규정.docx", b"\r\n" + ZIP_HEAD).problem_code == "FILE_UNSUPPORTED_TYPE"
