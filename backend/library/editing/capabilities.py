"""편집기가 다루는 형식(API 명세서 3절 "앱 안 문서 편집", 기능정의서 KH-F13 2항).

형식 레지스트리의 `edit_grade`가 편집 등급을 정한다. 지금 구현한 등급은 SOURCE_TEXT(원문 평문 편집기: 마크다운·텍스트·HTML)뿐이다.
서식·표·슬라이드 편집기(RICH_TEXT, TABLE_VALUES, SLIDE_FORM)는 `converters`가 파일을 만드는 뒤 단계에서 이 집합에 더한다.
UPLOAD_ONLY(PDF)와 이 집합 밖 형식은 편집을 시작할 수 없고 새로 만들 수도 없다.
"""

from library.formats import registry

EDITABLE_GRADES = ("SOURCE_TEXT",)


def is_editable(definition):
    """이 배포에 켜져 있고 구현한 편집 등급인 형식인가."""
    return definition in registry.enabled_formats() and definition.edit_grade in EDITABLE_GRADES


def is_editable_format(name):
    definition = registry.ALL_FORMATS.get(name)
    return definition is not None and is_editable(definition)
