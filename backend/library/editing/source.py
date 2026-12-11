"""원문 평문 편집기(마크다운·텍스트·HTML, `SOURCE_TEXT`)의 내용과 파일의 왕복(확장 D47, 기능정의서 KH-F13 5항 "마크다운을 열고 저장해도 바이트가 같다").

저장본은 원문 문자열 그대로 UTF-8 파일이고 `editor_source`는 비운다. 엄격한 UTF-8로 읽히는 파일은 글자 그대로(BOM 포함) 읽고 같은 글자를 같은 바이트로 쓴다.
UTF-8이 아닌 파일(CP949 등)은 읽기용 해석(`blocks.decode_text`)으로 글자를 얻고 저장할 때 UTF-8로 쓴다. 이 경우만 바이트가 바뀐다.
"""

from library.documents import storage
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
