"""형식 이름과 배포 설정 KH_ENABLED_FORMATS의 읽기·검증. 설정 파일이 import하므로 Django 설정에 기대지 않는다.

시작 때 한 번 검증한다(settings.py가 읽을 때 `parse_enabled_formats`, 시스템 검사가 `validate_enabled_formats`). 요청 경로에서는 다시 검증하지 않는다.
"""

from django.core.exceptions import ImproperlyConfigured

# registry.ALL_FORMATS의 키와 같아야 한다(시험이 대조한다). 순서는 표시 순서다.
FORMAT_NAMES = ("pdf", "docx", "pptx", "xlsx", "csv", "md", "html", "txt")
DEFAULT_ENABLED = "pdf,md,txt"  # 1단계 기본


def parse_enabled_formats(raw):
    """환경 변수 값(쉼표 구분)을 소문자 이름 목록으로 바꾼다. 비었거나 없으면 1단계 기본이고, 모르는 이름은 시작 실패다."""
    raw = (raw or "").strip() or DEFAULT_ENABLED
    parsed = []
    for item in raw.split(","):
        name = item.strip().lower()
        if name and name not in parsed:
            parsed.append(name)
    unknown = [name for name in parsed if name not in FORMAT_NAMES]
    if unknown:
        raise ImproperlyConfigured(f"KH_ENABLED_FORMATS에 모르는 형식이 있습니다: {unknown} (쓸 수 있는 이름: {', '.join(FORMAT_NAMES)})")
    return parsed


def validate_enabled_formats(value):
    """settings.ENABLED_FORMATS가 소문자 형식 이름의 목록인지 본다. 문제마다 문장 하나의 목록을 돌려준다."""
    if not isinstance(value, (list, tuple)):
        return [f"ENABLED_FORMATS는 목록이어야 합니다(지금 {type(value).__name__})."]
    return [f"ENABLED_FORMATS에 올바르지 않은 형식 이름이 있습니다: {name!r}" for name in value if name not in FORMAT_NAMES]
