"""확장자 + 매직 바이트 검사(시스템 아키텍처 2.1절). 둘이 모두 맞아야 통과하고, 이 배포에 켜지지 않은 형식과 등록 밖 형식은 뺀다.

업로드 접수가 파일 앞부분(HEAD_BYTES)만 넘겨 부른다. 크기 상한과 암호 PDF 같은 내용 검사는 이 함수의 일이 아니다.
"""

import codecs

from config.api_exceptions import ProblemError
from library.formats import registry

HEAD_BYTES = 8192

_REPLACE_FILE = {"next_action": "REPLACE_FILE"}


def _is_text(head):
    """NUL 바이트가 없고 UTF-8 또는 CP949로 읽히면 텍스트다. 머리 끝에서 잘린 문자는 봐준다."""
    if b"\x00" in head:
        return False
    for encoding in ("utf-8", "cp949"):
        try:
            codecs.getincrementaldecoder(encoding)("strict").decode(head, final=False)
            return True
        except UnicodeDecodeError:
            continue
    return False


def _other_magic_prefixes(definition):
    return {
        prefix
        for other in registry.ALL_FORMATS.values()
        for prefix in other.magic_prefixes
        if prefix not in definition.magic_prefixes
    }


def _magic_matches(definition, head):
    if definition.magic_prefixes:
        if definition.magic_window:
            window = head[: definition.magic_window]
            return any(prefix in window for prefix in definition.magic_prefixes)
        return head.startswith(definition.magic_prefixes)
    # 텍스트 형식: 다른 형식의 시그니처(PDF, ZIP)로 시작하는 내용은 확장자를 속인 것으로 본다.
    if head.startswith(tuple(_other_magic_prefixes(definition))):
        return False
    return _is_text(head)


def detect_format(filename, head):
    """켜진 형식 중 확장자와 매직 바이트가 모두 맞는 것을 돌려주고, 아니면 415 문제(ProblemError)를 던진다.

    확장자가 .pdf인데 내용이 PDF가 아니면 PDF_UNSUPPORTED_TYPE이고, 그 밖은 FILE_UNSUPPORTED_TYPE이다.
    """
    definition = registry.by_extension(filename)
    if definition is None:
        raise ProblemError("FILE_UNSUPPORTED_TYPE", extra=_REPLACE_FILE)
    if not _magic_matches(definition, head):
        code = "PDF_UNSUPPORTED_TYPE" if definition.name == "pdf" else "FILE_UNSUPPORTED_TYPE"
        raise ProblemError(code, extra=_REPLACE_FILE)
    return definition
