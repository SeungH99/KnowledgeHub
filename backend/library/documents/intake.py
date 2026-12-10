"""접수 단계의 동기 검증(시스템 아키텍처 5.2). 파일을 저장하기 전에, 요청이 들어온 그 자리에서 한다.

순서: 빈 파일 -> 확장자와 매직 바이트(둘 다 맞아야 한다, library/formats/sniff.py) -> 형식별 크기 상한 -> 암호 PDF -> 문서의 형식과 같은가.
거절은 모두 ProblemError(`next_action: REPLACE_FILE`)다. 손상, 텍스트 없는 스캔본, 쪽·장·행 수와 시간 한도는 파서가 판단하는 작업 실패다.
"""

from dataclasses import dataclass

from config.api_exceptions import ProblemError
from library.formats import pdf, registry, sniff

_REPLACE_FILE = {"next_action": "REPLACE_FILE"}


@dataclass(frozen=True)
class ValidatedUpload:
    format: str
    byte_size: int


def validate_upload(uploaded, expected_format=None):
    """업로드 파일(`UploadedFile`)을 검사해 형식과 크기를 돌려준다. 통과해도 파일 위치는 처음에 둔다."""
    size = uploaded.size
    if size == 0:
        raise ProblemError("FILE_UNSUPPORTED_TYPE", extra=_REPLACE_FILE)
    uploaded.seek(0)
    head = uploaded.read(sniff.HEAD_BYTES)
    uploaded.seek(0)
    definition = sniff.detect_format(uploaded.name, head)
    if size > registry.max_bytes(definition.name):
        raise ProblemError("PDF_TOO_LARGE" if definition.name == "pdf" else "FILE_TOO_LARGE", extra=_REPLACE_FILE)
    if definition.name == "pdf" and pdf.is_encrypted(uploaded):
        raise ProblemError("PDF_ENCRYPTED", extra=_REPLACE_FILE)
    if expected_format is not None and definition.name != expected_format:
        raise ProblemError("FORMAT_MISMATCH", extra=_REPLACE_FILE)
    return ValidatedUpload(format=definition.name, byte_size=size)
