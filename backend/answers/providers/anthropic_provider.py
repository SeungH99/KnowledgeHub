"""Claude Messages API 공급자(공식 `anthropic` SDK, 시스템 아키텍처 4.1 ⑦, 7절, OPEN-12·14).

요청: 모델 `claude-sonnet-5-5`, user 메시지 하나에 `search_result` 블록(문단마다 text 블록, 인용 켬)과 이전 질문 맥락(있을 때)과 현재 질문(이전 질문이 있으면 "현재 질문:" 이름표).
SDK `timeout`·`max_retries`를 명시한다(기본 10분·2회를 쓰지 않는다). `max_tokens`와 effort는 설정으로 고정하고, Sonnet 5.5가 400으로 거절하는
인자(`temperature` 등 표집 인자, 강제 `tool_choice`, `thinking: disabled`, 예산형 thinking)는 보내지 않는다. 서버 측 fallback도 보내지 않는다(ER-FALLBACK).
thinking은 `between_tools`(앞선 생각 없음, effort high 이하에서만 받는다)다. 스트리밍은 쓰지 않는다(`max_tokens`가 작아 10분 한도와 무관하고,
단계 이벤트는 답 글자 단위가 아니다).

공급자 실패는 예외로 올리지 않고 `Outcome`으로 돌려준다. 로그에는 상태와 요청 ID만 남기고 질문·문단·모델 응답 글은 남기지 않는다(OPEN-10).
"""

import logging
import threading

import anthropic

from answers.providers.base import Citation, Outcome, ProviderResponse, TextPart, Usage

logger = logging.getLogger("knowledgehub.answers")
# SDK는 DEBUG 수준에서 요청 본문(질문 원문과 문단)을 로그에 싣는다. 질문 원문은 로그에 남기지 않으므로(OPEN-10) 어떤 로그 설정에서도 WARNING 아래로 내려가지 않게 고정한다.
logging.getLogger("anthropic").setLevel(logging.WARNING)

# 4xx 가운데 요청 설정 오류가 아닌 것: 408은 시간 초과, 409는 잠금 시간 초과다(둘 다 SDK가 재시도한다). 서버가 일하다 멈췄을 수 있어 과금 가능으로 본다.
_RETRYABLE_CLIENT_STATUS = {408, 409}


def _clean_rejection(status):
    """서버가 생성 전에 요청을 거절한 응답(과금되지 않는다): 429를 포함한 4xx. 408·409와 5xx는 아니다."""
    return 400 <= status < 500 and status not in _RETRYABLE_CLIENT_STATUS


def _cap_retry_after(cap_seconds):
    """응답 훅: 재시도 대기 헤더를 cap보다 길지 않게 한다. SDK(2.20.0)의 대기 상한은 플랫폼 한도인 약 49.7일(4,294,967초)뿐이고
    `retry-after-ms`(밀리초)를 `retry-after`(초, 없으면 HTTP 날짜)보다 먼저 읽는다. 둘 다 줄이고, 숫자가 아닌 값은 지워 날짜까지 기다리지 않게 한다.
    처리 스레드가 시간 단위로 멈추는 것을 막는다. 공급자 하나를 처리 스레드 여럿이 함께 쓰므로 훅은 응답마다 상태를 두지 않는다."""

    def number(headers, name):
        value = headers.get(name)
        if value is None:
            return None
        try:
            return float(value)
        except ValueError:
            del headers[name]
            return None

    def hook(response):
        headers = response.headers
        milliseconds = number(headers, "retry-after-ms")
        if milliseconds is not None and milliseconds > cap_seconds * 1000:
            headers["retry-after-ms"] = str(int(cap_seconds * 1000))
        seconds = number(headers, "retry-after")
        if seconds is not None and seconds > cap_seconds:
            headers["retry-after"] = str(cap_seconds)

    return hook


def _citation(item):
    if getattr(item, "type", None) != "search_result_location":
        # 모델이 문서 인용 같은 다른 종류를 내면 쓸 수 없는 인용으로 바꿔 대조가 거절하게 한다.
        return Citation("", getattr(item, "cited_text", "") or "", -1, -1, -1)
    return Citation(
        item.source, item.cited_text, item.search_result_index, item.start_block_index, item.end_block_index
    )


def _usage(usage):
    return Usage(
        input_tokens=usage.input_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
    )


def build_messages(request):
    content = [
        {
            "type": "search_result",
            "source": result.source,
            "title": result.title,
            "content": [{"type": "text", "text": paragraph} for paragraph in result.paragraphs],
            "citations": {"enabled": True},
        }
        for result in request.results
    ]
    if request.prior_questions:
        lines = "\n".join(f"- {question}" for question in request.prior_questions)
        content.append({"type": "text", "text": f"이전 질문(해석용 맥락, 근거 아님):\n{lines}"})
    # 이전 질문이 있으면 현재 질문에 이름표를 붙인다. 이름표가 없으면 모델이 현재 질문을 이전 질문 목록의 일부로 읽는다(2026-12-14 측정: 후속 120회 중 20회).
    # 첫 질문은 이전 질문 목록이 없어 헷갈릴 일이 없으므로 모양을 그대로 둔다.
    question = f"현재 질문:\n{request.question}" if request.prior_questions else request.question
    content.append({"type": "text", "text": question})
    return [{"role": "user", "content": content}]


THINKING_TYPES = ("between_tools", "adaptive")  # Sonnet 5.5가 받는 값(마이그레이션 가이드 2026-12-13 확인). between_tools는 effort high 이하에서만 받는다.


class AnthropicProvider:
    def __init__(
        self, *, api_key, model, timeout, max_retries, max_tokens, effort, retry_after_cap_seconds=10, transport=None, thinking="between_tools"
    ):
        if thinking not in THINKING_TYPES:
            raise ValueError(f"thinking은 {' 또는 '.join(THINKING_TYPES)}여야 합니다: {thinking!r}")
        self.thinking = thinking
        self.model = model
        self.max_tokens = max_tokens
        self.effort = effort
        # `transport`는 시험이 네트워크 없이 SDK 전체 경로를 지나려고 쓴다. 운영은 기본 전송이다.
        # 시도마다(SDK 재시도 포함) 요청과 응답을 센다. 호출 하나의 시도 가운데 깨끗한 거절이 아닌 것이 있으면 과금됐을 수 있다.
        self._attempts = threading.local()
        http_client = anthropic.DefaultHttpxClient(
            transport=transport,
            event_hooks={
                "request": [self._count_request],
                "response": [self._count_response, _cap_retry_after(retry_after_cap_seconds)],
            },
        )
        self.client = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=max_retries, http_client=http_client)

    def _count_request(self, request):
        self._attempts.sent = getattr(self._attempts, "sent", 0) + 1

    def _count_response(self, response):
        if _clean_rejection(response.status_code):
            self._attempts.rejected = getattr(self._attempts, "rejected", 0) + 1

    def _possibly_billed(self):
        sent = getattr(self._attempts, "sent", 0)
        return sent > getattr(self._attempts, "rejected", 0)

    def generate(self, request):
        self._attempts.sent = self._attempts.rejected = 0
        try:
            message = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=request.system,
                messages=build_messages(request),
                thinking={"type": self.thinking},
                output_config={"effort": self.effort},
            )
        except anthropic.APITimeoutError:
            logger.warning("Claude 호출이 시간 초과로 끝났습니다")
            return ProviderResponse(Outcome.TIMEOUT, possibly_billed=self._possibly_billed())
        except anthropic.RateLimitError as error:
            logger.warning("Claude가 요청을 제한했습니다 request_id=%s", error.request_id)
            return ProviderResponse(Outcome.RATE_LIMITED, possibly_billed=self._possibly_billed())
        except anthropic.APIStatusError as error:
            status = error.status_code
            if 400 <= status < 500 and status not in _RETRYABLE_CLIENT_STATUS:
                # 요청 설정 오류(인증, 모델, 인자, 지출 한도 등). 모든 질의가 조용히 근거 전용이 될 수 있어 경보 대상이다(KH-F07).
                logger.error("Claude가 요청을 거절했습니다 status=%s request_id=%s", status, error.request_id)
                return ProviderResponse(Outcome.INVALID_REQUEST, possibly_billed=self._possibly_billed())
            logger.warning("Claude 서버 오류 status=%s request_id=%s", status, error.request_id)
            return ProviderResponse(Outcome.PROVIDER_ERROR, possibly_billed=self._possibly_billed())
        except anthropic.APIConnectionError:
            logger.warning("Claude에 연결하지 못했습니다")
            return ProviderResponse(Outcome.PROVIDER_ERROR, possibly_billed=self._possibly_billed())
        return self._parse(message)

    def _parse(self, message):
        usage = _usage(message.usage)
        meta = {"usage": usage, "response_id": message.id, "response_model": message.model}
        stop = message.stop_reason
        if stop == "refusal":
            return ProviderResponse(Outcome.REFUSED, **meta)
        if stop in ("max_tokens", "model_context_window_exceeded"):
            return ProviderResponse(Outcome.TRUNCATED, **meta)
        if stop != "end_turn":
            return ProviderResponse(Outcome.PROVIDER_ERROR, **meta)
        parts = [
            TextPart(block.text, [_citation(item) for item in (getattr(block, "citations", None) or [])])
            for block in message.content
            if block.type == "text"
        ]
        if not any(part.text.strip() for part in parts):
            return ProviderResponse(Outcome.EMPTY, **meta)
        return ProviderResponse(Outcome.OK, parts, **meta)
