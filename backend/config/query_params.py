"""쿼리 파라미터와 경로의 값을 해석하는 도구. ERP의 config/query_params.py에서 UUID 해석만 복사했다."""

import uuid


def parse_uuid(value):
    """하이픈 있는 표준 UUID 문자열만 받는다(대소문자 무관). 아니면 None."""
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        return None
    return parsed if str(parsed) == value.lower() else None
