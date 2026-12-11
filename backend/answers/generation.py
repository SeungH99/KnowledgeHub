"""생성 결과 표(시스템 아키텍처 4.2, API 명세서 4절): 공급자 결과를 `reason`·`GenerationCall.outcome`·안내 문구로 바꾸는 값과 시연 세션 한도 키."""

import hashlib

from answers.models import GenerationOutcome
from answers.providers.base import Outcome

WITHHELD_REASON = "NO_ALLOWED_EVIDENCE"
WITHHELD_MESSAGE = "현재 접근 가능한 자료에서 답변의 근거를 확인하지 못했습니다"
ANSWERED_REASON = "GENERATED"

# 공급자 결과 -> (결과 상태 reason, GenerationCall.outcome). 성공(OK)은 인용 대조가 정한다.
PROVIDER_FAILURES = {
    Outcome.RATE_LIMITED: ("PROVIDER_RATE_LIMITED", GenerationOutcome.RATE_LIMITED),
    Outcome.TIMEOUT: ("PROVIDER_TIMEOUT", GenerationOutcome.TIMEOUT),
    Outcome.REFUSED: ("PROVIDER_REFUSED", GenerationOutcome.REFUSED),
    Outcome.TRUNCATED: ("PROVIDER_TRUNCATED", GenerationOutcome.TRUNCATED),
    Outcome.EMPTY: ("PROVIDER_EMPTY", GenerationOutcome.EMPTY),
    Outcome.INVALID_REQUEST: ("PROVIDER_INVALID_REQUEST", GenerationOutcome.INVALID_REQUEST),
    Outcome.PROVIDER_ERROR: ("PROVIDER_ERROR", GenerationOutcome.PROVIDER_ERROR),
}

_LIMITED = "답변 생성을 사용할 수 없어 확인한 근거 문단만 보여 드립니다."
_RETRY = "답변을 만들지 못해 확인한 근거 문단만 보여 드립니다. 잠시 뒤 다시 질문해 보세요."
EVIDENCE_MESSAGES = {
    "GENERATION_DISABLED": _LIMITED,
    "PROVIDER_NOT_CONFIGURED": _LIMITED,
    "SESSION_QUOTA_REACHED": "체험 계정의 답변 생성 횟수를 모두 사용해 확인한 근거 문단만 보여 드립니다.",
    "DAILY_SPEND_CAP_REACHED": "오늘의 답변 생성 한도에 도달해 확인한 근거 문단만 보여 드립니다.",
    "PROVIDER_RATE_LIMITED": _RETRY,
    "PROVIDER_TIMEOUT": _RETRY,
    "PROVIDER_REFUSED": _RETRY,
    "PROVIDER_TRUNCATED": _RETRY,
    "PROVIDER_EMPTY": _RETRY,
    "PROVIDER_INVALID_REQUEST": _RETRY,
    "PROVIDER_ERROR": _RETRY,
    "CITATION_CHECK_FAILED": "답변의 근거를 모두 확인하지 못해 확인한 근거 문단만 보여 드립니다.",
    "PERMISSION_CHANGED": "답변을 만드는 동안 열람 권한이 바뀌어 지금 볼 수 있는 근거 문단만 보여 드립니다.",
}


def session_ref_of(visit_id):
    """시연 방문 세션의 한도 키. 방문 ID의 해시라 호출 기록만 봐서는 방문 세션을 알 수 없다(ERD 2.3)."""
    return hashlib.sha256(f"kh-session:{visit_id}".encode()).hexdigest()
