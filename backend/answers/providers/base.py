"""생성 공급자의 입력과 출력(시스템 아키텍처 4.1·4.2, 7절). 공급자 SDK 타입은 이 모양으로 바꿔 파이프라인에 넘긴다.

공급자 실패(429, 시간 초과, 거절, 잘림, 빈 응답, 4xx, 5xx)는 예외가 아니라 `Outcome`으로 돌려준다. 파이프라인은 이 값 하나로 근거 전용
결과와 `GenerationCall.outcome`을 정한다. 질문 원문과 문단은 로그에 싣지 않는다(OPEN-10).
"""

from dataclasses import dataclass, field
from enum import Enum


class Outcome(str, Enum):
    OK = "OK"
    RATE_LIMITED = "RATE_LIMITED"
    TIMEOUT = "TIMEOUT"
    REFUSED = "REFUSED"
    TRUNCATED = "TRUNCATED"
    EMPTY = "EMPTY"
    INVALID_REQUEST = "INVALID_REQUEST"
    PROVIDER_ERROR = "PROVIDER_ERROR"


@dataclass(frozen=True)
class SearchResultInput:
    """`search_result` 블록 하나. 문단마다 text 블록 하나다(인용 단위가 문단이 된다)."""

    source: str  # `kh:chunk:{chunk_id}`
    title: str
    paragraphs: list


@dataclass(frozen=True)
class GenerationRequest:
    system: str
    prior_questions: list  # 해석용 맥락일 뿐 근거가 아니다
    question: str
    results: list  # SearchResultInput 목록. 등장 순서가 `search_result_index`다(= `sent[]`의 순서)


@dataclass(frozen=True)
class Citation:
    source: str
    cited_text: str
    search_result_index: int
    start_block_index: int
    end_block_index: int  # 끝은 포함하지 않는다


@dataclass(frozen=True)
class TextPart:
    text: str
    citations: list = field(default_factory=list)


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass(frozen=True)
class ProviderResponse:
    outcome: Outcome
    parts: list = field(default_factory=list)  # TextPart 목록(OK일 때만)
    usage: Usage | None = None
    response_id: str | None = None
    response_model: str | None = None
    # 사용량(`usage`)을 모르는 실패에서 요청이 서버에 닿아 과금됐을 수 있는가. 공급자가 생성 전에 확실히 거절한 4xx뿐이면 False다.
    # 지출 정산이 이 값으로 예약액 전부 또는 0을 고른다(보수적 정산, 아키텍처 4.3 구현 메모 5).
    possibly_billed: bool = False
