"""형식 레지스트리: 형식 표 한 곳(시스템 아키텍처 2.1절, 확장 D24).

`GET formats/`가 이 표를 프런트에 주고 프런트는 아이콘, 편집기, 뷰어를 이 표로 고른다. 형식 하나를 더하는 일은 이 파일에 한 줄,
형식 모듈, 뷰어, 평가 질의를 더하는 것이다. 8개 형식이 모두 정의돼 있지만 배포 설정 `ENABLED_FORMATS`에 있는 형식만 노출한다
(1단계 기본 pdf, md, txt). 위치 종류는 `locator.py`가 정하고 여기서는 이름만 고른다.
"""

import importlib
from dataclasses import dataclass
from pathlib import PurePath

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from library.formats import locator

_ZIP = b"PK\x03\x04"
_TEXT_SUMMARY = "텍스트(NUL 바이트 없음, UTF-8 또는 CP949)"
_ZIP_SUMMARY = "PK 03 04(ZIP)"


@dataclass(frozen=True)
class FormatDefinition:
    name: str
    label: str
    extensions: tuple
    locator_kind: str
    viewer: str  # pdfjs | html | table_html
    edit_grade: str  # 편집 등급 이름(API 명세서 "OpenAPI에서 확정" 항목의 잠정 이름)
    icon_key: str  # Lucide 아이콘 이름(화면정의서 DR45)
    chunk_scope: str  # page: 한 쪽 안 연속 문단, document: 문서 안 연속 블록
    magic_summary: str  # 매직 바이트 요약(GET formats/에 나간다)
    magic_prefixes: tuple  # 파일 첫 바이트가 이 중 하나로 시작해야 한다. 비어 있으면 텍스트 검사(sniff.py)
    magic_window: int = 0  # 0보다 크면 시그니처가 파일 앞 이 바이트 안 어디에 있어도 된다(PDF 사양은 1024바이트)

    def __post_init__(self):
        if self.locator_kind not in locator.LOCATOR_KINDS:
            raise ValueError(f"{self.name}: 알 수 없는 위치 종류 {self.locator_kind!r}")


# 표시 순서이기도 하다. 편집 등급 이름은 잠정이다: UPLOAD_ONLY(업로드 읽기 전용 + 새 버전), SOURCE_TEXT(원문 평문 편집기),
# RICH_TEXT(서식 편집기), TABLE_VALUES(표 편집기, 값만), SLIDE_FORM(슬라이드별 편집기).
ALL_FORMATS = {
    definition.name: definition
    for definition in (
        FormatDefinition(
            name="pdf", label="PDF", extensions=(".pdf",), locator_kind="page", viewer="pdfjs", edit_grade="UPLOAD_ONLY",
            icon_key="file-text", chunk_scope="page", magic_summary="%PDF-", magic_prefixes=(b"%PDF-",), magic_window=1024,
        ),
        FormatDefinition(
            name="docx", label="Word", extensions=(".docx",), locator_kind="heading", viewer="html", edit_grade="RICH_TEXT",
            icon_key="file-type", chunk_scope="document", magic_summary=_ZIP_SUMMARY, magic_prefixes=(_ZIP,),
        ),
        FormatDefinition(
            name="pptx", label="PowerPoint", extensions=(".pptx",), locator_kind="slide", viewer="html", edit_grade="SLIDE_FORM",
            icon_key="presentation", chunk_scope="document", magic_summary=_ZIP_SUMMARY, magic_prefixes=(_ZIP,),
        ),
        FormatDefinition(
            name="xlsx", label="Excel", extensions=(".xlsx",), locator_kind="sheet_range", viewer="table_html",
            edit_grade="TABLE_VALUES", icon_key="file-spreadsheet", chunk_scope="document",
            magic_summary=_ZIP_SUMMARY, magic_prefixes=(_ZIP,),
        ),
        FormatDefinition(
            name="csv", label="CSV", extensions=(".csv",), locator_kind="sheet_range", viewer="table_html",
            edit_grade="TABLE_VALUES", icon_key="sheet", chunk_scope="document", magic_summary=_TEXT_SUMMARY, magic_prefixes=(),
        ),
        FormatDefinition(
            name="md", label="마크다운", extensions=(".md",), locator_kind="heading", viewer="html", edit_grade="SOURCE_TEXT",
            icon_key="file-pen-line", chunk_scope="document", magic_summary=_TEXT_SUMMARY, magic_prefixes=(),
        ),
        FormatDefinition(
            name="html", label="HTML", extensions=(".html",), locator_kind="heading", viewer="html", edit_grade="SOURCE_TEXT",
            icon_key="file-code", chunk_scope="document", magic_summary=_TEXT_SUMMARY, magic_prefixes=(),
        ),
        FormatDefinition(
            name="txt", label="텍스트", extensions=(".txt",), locator_kind="line", viewer="html", edit_grade="SOURCE_TEXT",
            icon_key="file", chunk_scope="document", magic_summary=_TEXT_SUMMARY, magic_prefixes=(),
        ),
    )
}


def enabled_formats():
    """이 배포에 켜진 형식(레지스트리 순서). 설정에 모르는 이름이 있으면 조용히 넘기지 않고 설정 오류로 낸다."""
    wanted = set(settings.ENABLED_FORMATS)
    unknown = wanted - ALL_FORMATS.keys()
    if unknown:
        raise ImproperlyConfigured(f"KH_ENABLED_FORMATS에 모르는 형식이 있습니다: {sorted(unknown)}")
    return [definition for definition in ALL_FORMATS.values() if definition.name in wanted]


def format_module(name):
    """형식 모듈(library/formats/<name>.py: parse(), to_html()). 아직 구현하지 않은 형식은 NotImplementedError다."""
    if name not in ALL_FORMATS:
        raise KeyError(name)
    try:
        return importlib.import_module(f"library.formats.{name}")
    except ModuleNotFoundError as error:
        if error.name != f"library.formats.{name}":
            raise
        raise NotImplementedError(f"{name} 형식 모듈이 아직 없습니다.") from error


def max_bytes(name):
    return settings.UPLOAD_MAX_BYTES[name]


def by_extension(filename):
    """파일 이름의 확장자(대소문자 무시)에 맞는, 켜진 형식. 없으면 None."""
    suffix = PurePath(filename).suffix.lower()
    for definition in enabled_formats():
        if suffix in definition.extensions:
            return definition
    return None
