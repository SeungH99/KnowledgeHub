"""접수 단계의 동기 검증(시스템 아키텍처 5.2, API 명세서 3절·9절): 확장자+매직 바이트, 형식별 크기 상한, 암호 PDF, 문서 형식 일치."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from reportlab.pdfgen import canvas

from config.api_exceptions import ProblemError
from library.documents import intake
from library.formats import pdf as pdf_format
from tests.format_samples import make_simple_pdf


def upload(content, name):
    return SimpleUploadedFile(name, content)


@pytest.fixture
def pdf_bytes(tmp_path):
    path = tmp_path / "ok.pdf"
    make_simple_pdf(path, [["가상 구매 절차 첫 문단입니다."]])
    return path.read_bytes()


@pytest.fixture
def encrypted_pdf_bytes(tmp_path):
    path = tmp_path / "locked.pdf"
    sheet = canvas.Canvas(str(path), encrypt="가상-암호")
    sheet.drawString(72, 720, "secret")
    sheet.showPage()
    sheet.save()
    return path.read_bytes()


def rejection(file, **kwargs):
    with pytest.raises(ProblemError) as caught:
        intake.validate_upload(file, **kwargs)
    return caught.value


def test_a_valid_pdf_markdown_and_text_file_pass_and_report_their_format(pdf_bytes):
    assert intake.validate_upload(upload(pdf_bytes, "가상 규정.pdf")).format == "pdf"
    assert intake.validate_upload(upload("# 제목\n본문".encode(), "메모.MD")).format == "md"
    assert intake.validate_upload(upload("본문 한 줄".encode(), "목록.txt")).format == "txt"


def test_the_file_position_is_rewound_after_validation(pdf_bytes):
    file = upload(pdf_bytes, "가상.pdf")

    intake.validate_upload(file)

    assert file.read(5) == b"%PDF-"


def test_an_empty_file_is_unsupported():
    error = rejection(upload(b"", "빈 파일.txt"))

    assert (error.problem_code, error.extra) == ("FILE_UNSUPPORTED_TYPE", {"next_action": "REPLACE_FILE"})


@pytest.mark.parametrize("name", ["메모.hwp", "확장자 없음", "보고.docx"])
def test_unsupported_or_not_enabled_extensions_are_415(name):
    assert rejection(upload(b"abc", name)).problem_code == "FILE_UNSUPPORTED_TYPE"


def test_a_pdf_name_with_other_content_is_pdf_unsupported_type():
    assert rejection(upload("텍스트일 뿐".encode(), "가짜.pdf")).problem_code == "PDF_UNSUPPORTED_TYPE"


def test_a_text_name_with_pdf_content_is_unsupported(pdf_bytes):
    assert rejection(upload(pdf_bytes, "가짜.txt")).problem_code == "FILE_UNSUPPORTED_TYPE"


def test_a_file_over_its_format_cap_is_413_and_pdf_uses_its_own_code(settings, pdf_bytes):
    settings.UPLOAD_MAX_BYTES = {**settings.UPLOAD_MAX_BYTES, "md": 10, "pdf": len(pdf_bytes) - 1}

    markdown = rejection(upload(b"#" * 11, "큼.md"))
    pdf = rejection(upload(pdf_bytes, "큼.pdf"))

    assert (markdown.problem_code, markdown.extra) == ("FILE_TOO_LARGE", {"next_action": "REPLACE_FILE"})
    assert (pdf.problem_code, pdf.extra) == ("PDF_TOO_LARGE", {"next_action": "REPLACE_FILE"})


def test_a_file_exactly_at_the_cap_passes(settings):
    settings.UPLOAD_MAX_BYTES = {**settings.UPLOAD_MAX_BYTES, "md": 10}

    assert intake.validate_upload(upload(b"#" * 10, "딱.md")).format == "md"


def test_an_encrypted_pdf_is_422(encrypted_pdf_bytes):
    error = rejection(upload(encrypted_pdf_bytes, "잠금.pdf"))

    assert (error.problem_code, error.extra) == ("PDF_ENCRYPTED", {"next_action": "REPLACE_FILE"})


def test_pdf_is_encrypted_tells_the_two_apart(pdf_bytes, encrypted_pdf_bytes):
    import io

    assert pdf_format.is_encrypted(io.BytesIO(encrypted_pdf_bytes)) is True
    assert pdf_format.is_encrypted(io.BytesIO(pdf_bytes)) is False


def test_a_broken_pdf_passes_intake_and_fails_in_the_worker_later():
    # 손상(PDF_CORRUPTED)은 파서가 판단하는 작업 실패다(시스템 아키텍처 5.2). 접수는 시그니처와 암호만 본다.
    assert intake.validate_upload(upload(b"%PDF-1.4 broken body", "깨짐.pdf")).format == "pdf"


def test_a_file_of_another_format_than_the_document_is_a_format_mismatch(pdf_bytes):
    error = rejection(upload("본문".encode(), "메모.md"), expected_format="pdf")

    assert (error.problem_code, error.extra) == ("FORMAT_MISMATCH", {"next_action": "REPLACE_FILE"})
    assert intake.validate_upload(upload(pdf_bytes, "a.pdf"), expected_format="pdf").format == "pdf"


def pubsec_pdf_bytes():
    """인증서 방식(/Adobe.PubSec) 암호가 걸린 최소 PDF. 표준 암호 처리기가 아니라 pdfminer가 PDFEncryptionNotSupported를 던진다."""
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[]/Count 0>>",
        b"<</Filter/Adobe.PubSec/SubFilter/adbe.pkcs7.s4/V 4/Length 128>>",
    ]
    out = b"%PDF-1.7\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 4\n0000000000 65535 f \n" + b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += b"trailer\n<</Size 4/Root 1 0 R/Encrypt 3 0 R/ID[<00112233445566778899aabbccddeeff><00112233445566778899aabbccddeeff>]>>\n"
    out += f"startxref\n{xref_at}\n%%EOF\n".encode()
    return out


def test_a_certificate_encrypted_pdf_is_also_422_pdf_encrypted():
    import io

    error = rejection(upload(pubsec_pdf_bytes(), "인증서 암호.pdf"))

    assert (error.problem_code, error.extra) == ("PDF_ENCRYPTED", {"next_action": "REPLACE_FILE"})
    assert pdf_format.is_encrypted(io.BytesIO(pubsec_pdf_bytes())) is True
