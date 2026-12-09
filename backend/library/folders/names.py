"""폴더 이름 규칙. 요청 본문(serializers)과 조직 루트 폴더 이름(services, 마이그레이션)이 같은 규칙을 쓴다."""

import unicodedata

NAME_MAX_LENGTH = 200
# 이름에 쓸 수 없는 유니코드 범주: 제어(Cc), 서식(Cf: 방향 덮어쓰기 U+202E, 폭 없는 공백 등), 줄·문단 구분(Zl, Zp).
FORBIDDEN_NAME_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})
ROOT_FALLBACK_NAME = "루트 폴더"


def _forbidden(char):
    return unicodedata.category(char) in FORBIDDEN_NAME_CATEGORIES


def clean_folder_name(value):
    """요청의 폴더 이름을 검사한다. 공백을 다듬은 뒤 1~200자이고 `/`와 금지 범주 문자가 없어야 하고, 아니면 ValueError다."""
    name = value.strip()
    if not name or len(name) > NAME_MAX_LENGTH:
        raise ValueError("이름은 1자 이상 200자 이하여야 합니다.")
    if "/" in name or any(_forbidden(char) for char in name):
        raise ValueError("슬래시와 제어·서식 문자는 쓸 수 없습니다.")
    return name


def root_folder_name(organization_name):
    """조직 이름으로 루트 폴더 이름을 만든다. 요청이 아니라 시스템이 만드는 이름이라 거절하지 않고 같은 규칙에 맞게 고친다.

    `/`는 `-`로 바꾸고 금지 범주 문자는 지우며 앞뒤 공백을 다듬고 200자로 자른다. 아무것도 남지 않으면 고정 이름이다.
    이 이름은 만들 때 한 번 정해지고 조직 이름을 바꿔도 따라가지 않는다(마이그레이션 0002는 같은 규칙의 사본을 쓴다).
    """
    kept = "".join(char for char in organization_name.replace("/", "-") if not _forbidden(char))
    return kept.strip()[:NAME_MAX_LENGTH].strip() or ROOT_FALLBACK_NAME
