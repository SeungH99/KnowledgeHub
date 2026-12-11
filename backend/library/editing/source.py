"""원문 평문 편집기(마크다운·텍스트·HTML, `SOURCE_TEXT`)의 내용과 파일의 왕복(확장 D47, 기능정의서 KH-F13 5항 "마크다운을 열고 저장해도 바이트가 같다").

저장본은 원문 문자열 그대로 UTF-8 파일이고 `editor_source`는 비운다. 엄격한 UTF-8로 읽히는 파일은 글자 그대로(BOM 포함) 읽고 같은 글자를 같은 바이트로 쓴다.
UTF-8이 아닌 파일(CP949 등)은 읽기용 해석(`blocks.decode_text`)으로 글자를 얻고 저장할 때 UTF-8로 쓴다. 이 경우만 바이트가 바뀐다.
"""

from django.conf import settings

from config.api_exceptions import ProblemError
from library.documents import storage
from library.formats import registry
from library.formats.blocks import decode_text


def decode(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return decode_text(raw)


def read_version_text(version):
    """버전의 원본 파일을 글자로 읽는다. 파일이 저장소에 없으면 FileNotFoundError다."""
    with storage.open_original(version.storage_key) as handle:
        return decode(handle.read())


def encode(text):
    return text.encode("utf-8")


_SCHEMA_VIOLATION = {"next_action": "CONTACT_OPERATOR"}
_TOO_LARGE_RECOVERY = "내용을 줄여 다시 저장하세요."


_ORIGINAL_TOO_LARGE_RECOVERY = "이 버전은 편집기로 열 수 없을 만큼 큽니다. 파일을 줄여 새 버전으로 올려 바꾸세요."


def validate_content(document, schema_version, content, *, too_large_recovery=_TOO_LARGE_RECOVERY):
    """원문 평문 임시 저장의 검증(확장 D62, D66). 통과하면 UTF-8 바이트를 돌려준다.

    스키마: `schema_version`이 지금 버전(EDITOR_SOURCE_SCHEMA_VERSION)이고 `content`가 문자열이다. PostgreSQL jsonb는 NUL 글자를 저장하지 못하고
    파일은 짝 없는 서로게이트를 UTF-8로 쓰지 못하므로 둘도 스키마 위반이다(422 EDITOR_SCHEMA_VIOLATION). 크기: UTF-8 바이트가
    min(편집기 JSON 상한, 형식별 업로드 상한)을 넘으면 413 LIMIT_EXCEEDED(limit_kind EDITOR_BYTES, next_action 없음)다.
    """
    if schema_version != settings.EDITOR_SOURCE_SCHEMA_VERSION or not isinstance(content, str) or "\x00" in content:
        raise ProblemError("EDITOR_SCHEMA_VIOLATION", extra=_SCHEMA_VIOLATION)
    try:
        data = encode(content)
    except UnicodeEncodeError:
        raise ProblemError("EDITOR_SCHEMA_VIOLATION", extra=_SCHEMA_VIOLATION) from None
    if len(data) > min(settings.EDITOR_JSON_MAX_BYTES, registry.max_bytes(document.format)):
        raise ProblemError("LIMIT_EXCEEDED", extra={"limit_kind": "EDITOR_BYTES"}, recovery=too_large_recovery)
    return data


def check_openable(document, text):
    """최신 버전의 원문을 편집기가 담을 수 있는지 임대나 임시 저장을 쓰기 전에 확인한다(편집 시작, 충돌 사본 전환).

    업로드 접수는 앞 8 KiB만 NUL을 보고 크기를 원본 바이트로 재므로, 접수된 파일도 jsonb에 못 담는 글자(NUL)가 있거나 UTF-8로 바꾸면 편집기 상한을
    넘을 수 있다(CP949 한글은 2바이트에서 3바이트가 된다). 자동 저장·저장과 같은 검사(validate_content)를 쓰므로 응답도 같다:
    NUL은 422 EDITOR_SCHEMA_VIOLATION, 크기는 413 LIMIT_EXCEEDED(limit_kind EDITOR_BYTES)이고 복구 안내만 "새 버전으로 올려 바꾸세요"다.
    """
    validate_content(document, settings.EDITOR_SOURCE_SCHEMA_VERSION, text, too_large_recovery=_ORIGINAL_TOO_LARGE_RECOVERY)
