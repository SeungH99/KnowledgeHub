"""문서 표시 이름(`Document.title`, 확장자를 포함한 파일 이름) 규칙. 묶음 등록의 파일 이름과 이름 바꾸기가 같은 규칙을 쓴다."""

import unicodedata

from library.folders.names import FORBIDDEN_NAME_CATEGORIES

TITLE_MAX_LENGTH = 255


def clean_title(value):
    """공백을 다듬은 뒤 1~255자이고 경로 구분자(/, \\)와 제어·서식 문자가 없어야 한다. 아니면 ValueError다."""
    title = value.strip()
    if not title or len(title) > TITLE_MAX_LENGTH:
        raise ValueError("파일 이름은 1자 이상 255자 이하여야 합니다.")
    if "/" in title or "\\" in title or any(unicodedata.category(char) in FORBIDDEN_NAME_CATEGORIES for char in title):
        raise ValueError("파일 이름에 경로 구분자와 제어·서식 문자는 쓸 수 없습니다.")
    return title
