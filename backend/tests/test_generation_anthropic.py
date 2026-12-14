"""Anthropic SDK 공급자(`answers/providers/anthropic_provider.py`). 네트워크 없이 httpx2 MockTransport로 SDK 전체 경로를 지난다.

요청 모양(모델, `search_result`, 인용 켜짐, 금지된 인자 없음), 호출 설정(timeout, max_retries), 응답 해석(stop_reason, 인용, 사용량),
오류 분류(429, 시간 초과, 4xx, 5xx, 연결 실패)를 확인한다. 이 시험은 진짜 API를 부르지 않는다.
"""

import json

import httpx2
import pytest

from answers.providers.anthropic_provider import AnthropicProvider, build_messages
from answers.providers.base import GenerationRequest, Outcome, SearchResultInput

CHUNK = "kh:chunk:aaaaaaaa-0000-4000-8000-000000000001"


def make_request(prior=()):
    return GenerationRequest(
        system="가상 시스템 프롬프트",
        prior_questions=list(prior),
        question="발주 승인은 누가 하나요?",
        results=[
            SearchResultInput(source=CHUNK, title="가상 구매 규정 · 2쪽", paragraphs=["구매 절차를 따른다.", "발주 승인은 구매팀장이 한다."])
        ],
    )


def message(content, stop_reason="end_turn", **extra):
    return {
        "id": "msg_fake_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 30, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 7},
        **extra,
    }


CITED = message(
    [
        {
            "type": "text",
            "text": "발주 승인은 구매팀장이 합니다.",
            "citations": [
                {
                    "type": "search_result_location",
                    "cited_text": "발주 승인은 구매팀장이 한다.",
                    "source": CHUNK,
                    "title": "가상 구매 규정 · 2쪽",
                    "search_result_index": 0,
                    "start_block_index": 1,
                    "end_block_index": 2,
                }
            ],
        },
        {"type": "text", "text": "\n\n"},
    ]
)


def provider_with(handler, **options):
    options.setdefault("max_retries", 0)
    return AnthropicProvider(
        api_key="sk-ant-test-not-real",
        model="claude-sonnet-5-5",
        timeout=45.0,
        max_tokens=1500,
        effort="medium",
        transport=httpx2.MockTransport(handler),
        **options,
    )


def respond(status=200, body=None):
    def handler(request):
        return httpx2.Response(status, json=body if body is not None else message([]))

    return handler


def error_body(kind, text="x"):
    return {"type": "error", "error": {"type": kind, "message": text}, "request_id": "req_fake"}


def test_the_request_has_the_model_search_results_with_citations_and_no_sampling_arguments():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=CITED)

    provider_with(handler).generate(make_request(prior=["지난 질문입니다."]))

    (body,) = sent
    assert body["model"] == "claude-sonnet-5-5"
    assert body["max_tokens"] == 1500
    assert body["system"] == "가상 시스템 프롬프트"
    assert body["output_config"] == {"effort": "medium"}
    assert body["thinking"] == {"type": "between_tools"}
    for forbidden in ("temperature", "top_p", "top_k", "tool_choice", "tools", "fallbacks", "stream"):
        assert forbidden not in body
    (user,) = body["messages"]
    assert user["role"] == "user"
    result, context, question = user["content"]
    assert result == {
        "type": "search_result",
        "source": CHUNK,
        "title": "가상 구매 규정 · 2쪽",
        "content": [{"type": "text", "text": "구매 절차를 따른다."}, {"type": "text", "text": "발주 승인은 구매팀장이 한다."}],
        "citations": {"enabled": True},
    }
    assert context["type"] == "text" and "해석용 맥락" in context["text"] and "근거 아님" in context["text"]
    assert "지난 질문입니다." in context["text"]
    assert question == {"type": "text", "text": "현재 질문:\n발주 승인은 누가 하나요?"}


def test_the_current_question_is_labelled_apart_from_the_prior_question_list():
    content = build_messages(make_request(prior=["첫 질문", "둘째 질문"]))[0]["content"]

    assert [block["text"] for block in content if block["type"] == "text"] == [
        "이전 질문(해석용 맥락, 근거 아님):\n- 첫 질문\n- 둘째 질문",
        "현재 질문:\n발주 승인은 누가 하나요?",
    ]


def test_without_prior_questions_there_is_no_context_block():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=CITED)

    provider_with(handler).generate(make_request())

    kinds = [block["type"] for block in sent[0]["messages"][0]["content"]]
    assert kinds == ["search_result", "text"]
    assert sent[0]["messages"][0]["content"][1] == {"type": "text", "text": "발주 승인은 누가 하나요?"}  # 첫 질문 모양은 그대로(이름표 없음)


def test_a_cited_answer_is_parsed_with_citations_and_usage():
    response = provider_with(respond(200, CITED)).generate(make_request())

    assert response.outcome is Outcome.OK
    first, second = response.parts
    assert first.text == "발주 승인은 구매팀장이 합니다."
    (citation,) = first.citations
    assert (citation.source, citation.search_result_index) == (CHUNK, 0)
    assert (citation.start_block_index, citation.end_block_index) == (1, 2)
    assert citation.cited_text == "발주 승인은 구매팀장이 한다."
    assert second.text == "\n\n" and second.citations == []
    assert (response.usage.input_tokens, response.usage.output_tokens) == (120, 30)
    assert (response.usage.cache_read_input_tokens, response.usage.cache_creation_input_tokens) == (5, 7)
    assert response.response_id == "msg_fake_1"
    assert response.response_model == "claude-sonnet-5-5"


def test_a_citation_of_another_kind_comes_back_as_an_unusable_citation():
    body = message(
        [
            {
                "type": "text",
                "text": "페이지 인용",
                "citations": [
                    {"type": "page_location", "cited_text": "x", "document_index": 0, "document_title": None, "start_page_number": 1, "end_page_number": 2}
                ],
            }
        ]
    )

    (part,) = provider_with(respond(200, body)).generate(make_request()).parts

    (citation,) = part.citations
    assert citation.source == "" and citation.search_result_index == -1


def test_a_response_that_hit_max_tokens_is_truncated_and_still_reports_usage():
    response = provider_with(respond(200, message([{"type": "text", "text": "잘린 답"}], "max_tokens"))).generate(make_request())

    assert response.outcome is Outcome.TRUNCATED
    assert response.parts == []
    assert response.usage.output_tokens == 30


def test_a_refusal_stop_reason_is_a_refusal():
    body = message([], "refusal", stop_details={"type": "refusal", "category": "general_harms", "explanation": "x"})

    response = provider_with(respond(200, body)).generate(make_request())

    assert response.outcome is Outcome.REFUSED
    assert response.parts == []


@pytest.mark.parametrize("content", [[], [{"type": "text", "text": ""}], [{"type": "thinking", "thinking": "", "signature": "s"}]])
def test_an_end_turn_without_any_text_is_empty(content):
    assert provider_with(respond(200, message(content))).generate(make_request()).outcome is Outcome.EMPTY


@pytest.mark.parametrize("stop_reason", ["tool_use", "pause_turn", "stop_sequence"])
def test_a_stop_reason_the_request_cannot_cause_is_a_provider_error(stop_reason):
    body = message([{"type": "text", "text": "x"}], stop_reason)

    assert provider_with(respond(200, body)).generate(make_request()).outcome is Outcome.PROVIDER_ERROR


def test_the_context_window_stop_is_a_truncation():
    body = message([{"type": "text", "text": "x"}], "model_context_window_exceeded")

    assert provider_with(respond(200, body)).generate(make_request()).outcome is Outcome.TRUNCATED


@pytest.mark.parametrize(
    "status, kind, outcome",
    [
        (429, "rate_limit_error", Outcome.RATE_LIMITED),
        (400, "invalid_request_error", Outcome.INVALID_REQUEST),
        (401, "authentication_error", Outcome.INVALID_REQUEST),
        (403, "permission_error", Outcome.INVALID_REQUEST),
        (404, "not_found_error", Outcome.INVALID_REQUEST),
        (413, "request_too_large", Outcome.INVALID_REQUEST),
        (422, "invalid_request_error", Outcome.INVALID_REQUEST),
        (500, "api_error", Outcome.PROVIDER_ERROR),
        (529, "overloaded_error", Outcome.PROVIDER_ERROR),
        (504, "timeout_error", Outcome.PROVIDER_ERROR),
    ],
)
def test_http_errors_are_classified(status, kind, outcome):
    response = provider_with(respond(status, error_body(kind))).generate(make_request())

    assert response.outcome is outcome
    assert response.usage is None


def test_a_client_side_timeout_is_a_timeout():
    def handler(request):
        raise httpx2.ReadTimeout("slow", request=request)

    assert provider_with(handler).generate(make_request()).outcome is Outcome.TIMEOUT


def test_a_connection_failure_is_a_provider_error():
    def handler(request):
        raise httpx2.ConnectError("down", request=request)

    assert provider_with(handler).generate(make_request()).outcome is Outcome.PROVIDER_ERROR


def test_the_client_has_explicit_timeout_and_retries_not_the_sdk_defaults():
    provider = provider_with(respond(), max_retries=1)

    assert provider.client.timeout == 45.0
    assert provider.client.max_retries == 1


def test_a_retriable_error_is_retried_up_to_max_retries_then_reported():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx2.Response(429, json=error_body("rate_limit_error"), headers={"retry-after": "0"})

    response = provider_with(handler, max_retries=1).generate(make_request())

    assert response.outcome is Outcome.RATE_LIMITED
    assert len(calls) == 2


def test_the_error_log_has_no_question_or_paragraph_text(caplog):
    caplog.set_level("DEBUG")

    provider_with(respond(500, error_body("api_error", "서버 문제"))).generate(make_request(prior=["비밀 이전 질문"]))

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "발주 승인은 누가 하나요?" not in logged and "비밀 이전 질문" not in logged and "구매 절차" not in logged


def test_a_huge_retry_after_is_cut_to_the_cap_so_the_wall_clock_stays_bounded():
    # SDK 2.20.0은 retry-after만큼 기다리고 상한은 약 49.7일뿐이다. 응답 헤더 값을 줄이지 않으면 처리 스레드가 시간 단위로 멈출 수 있다.
    import time

    calls = []

    def handler(request):
        calls.append(1)
        return httpx2.Response(429, json=error_body("rate_limit_error"), headers={"retry-after": "3600"})

    provider = provider_with(handler, max_retries=1, retry_after_cap_seconds=0.05)
    started = time.monotonic()
    response = provider.generate(make_request())

    assert response.outcome is Outcome.RATE_LIMITED
    assert len(calls) == 2
    assert time.monotonic() - started < 5


def test_the_retry_after_cap_holds_when_two_threads_responses_interleave():
    # 공급자는 프로세스 하나에 하나이고 처리 스레드 여럿이 같은 응답 훅을 쓴다. 한 응답을 다루는 도중 다른 스레드의 응답이 끼어들어도
    # 각 응답의 헤더가 따로 줄어야 한다. 끼어듦은 첫 응답의 헤더를 처음 읽을 때 둘째 응답의 훅을 부르는 것으로 재현한다.
    from types import SimpleNamespace

    from answers.providers.anthropic_provider import _cap_retry_after

    hook = _cap_retry_after(10)
    second = SimpleNamespace(headers=httpx2.Headers({"retry-after": "3600"}))

    class Interleaving(httpx2.Headers):
        interrupted = False

        def get(self, key, default=None):
            if not Interleaving.interrupted:
                Interleaving.interrupted = True
                hook(second)
            return super().get(key, default)

    first = SimpleNamespace(headers=Interleaving({"retry-after": "3600"}))
    hook(first)

    assert first.headers["retry-after"] == "10"
    assert second.headers["retry-after"] == "10"


@pytest.mark.parametrize(
    "headers",
    [
        {"retry-after-ms": "3600000"},  # SDK 2.20.0은 retry-after-ms(밀리초)를 retry-after보다 먼저 읽는다
        {"retry-after-ms": "3600000", "retry-after": "1"},
        {"retry-after-ms": "3600000", "retry-after": "3600"},
        {"retry-after-ms": "not-a-number", "retry-after": "3600"},
    ],
)
def test_a_huge_retry_after_ms_is_cut_to_the_cap_too(headers):
    import time

    calls = []

    def handler(request):
        calls.append(1)
        return httpx2.Response(429, json=error_body("rate_limit_error"), headers=headers)

    provider = provider_with(handler, max_retries=1, retry_after_cap_seconds=0.05)
    started = time.monotonic()
    response = provider.generate(make_request())

    assert response.outcome is Outcome.RATE_LIMITED
    assert len(calls) == 2
    assert time.monotonic() - started < 5


# 사용량을 모르는 실패의 과금 가능성(`possibly_billed`): 공급자가 확실히 생성 전에 거절한 4xx뿐이면 False, 그 밖에는 True(보수적)다.
# max_retries=1이라 앞선 시도(시간 초과, 연결 실패, 5xx)가 이미 과금됐을 수 있으므로 모든 시도를 본다.

def sequence(*steps):
    """시도마다 다음 단계를 낸다. 숫자는 그 상태의 오류 응답, 'timeout'·'connect'는 전송 실패다."""
    remaining = list(steps)
    calls = []

    def handler(request):
        calls.append(1)
        step = remaining.pop(0)
        if step == "timeout":
            raise httpx2.ReadTimeout("slow", request=request)
        if step == "connect":
            raise httpx2.ConnectError("down", request=request)
        return httpx2.Response(step, json=error_body("api_error"), headers={"retry-after": "0"})

    return handler, calls


@pytest.mark.parametrize(
    "steps, billed",
    [
        ((429,), False),
        ((400,), False),
        ((401,), False),
        ((403,), False),
        ((404,), False),
        ((413,), False),
        ((422,), False),
        ((429, 429), False),
        ((500,), True),
        ((504,), True),
        ((529,), True),
        ((408,), True),
        ((409,), True),
        (("timeout",), True),
        (("connect",), True),
        (("timeout", 429), True),  # 첫 시도가 시간 초과, 재시도가 429: 첫 시도는 과금됐을 수 있다
        ((500, 429), True),
        ((429, 500), True),
        ((429, "timeout"), True),
        (("connect", "connect"), True),
    ],
)
def test_a_failure_without_usage_is_possibly_billed_unless_every_attempt_was_a_clean_rejection(steps, billed):
    handler, calls = sequence(*steps)

    response = provider_with(handler, max_retries=len(steps) - 1).generate(make_request())

    assert len(calls) == len(steps)
    assert response.usage is None
    assert response.possibly_billed is billed


def test_a_provider_instance_does_not_leak_attempt_counts_between_calls():
    handler, _ = sequence(500, 429)
    provider = provider_with(handler, max_retries=0)

    assert provider.generate(make_request()).possibly_billed is True
    assert provider.generate(make_request()).possibly_billed is False  # 앞 호출의 500이 이 호출로 새지 않는다


def test_a_successful_response_is_not_flagged():
    assert provider_with(respond(200, CITED)).generate(make_request()).possibly_billed is False


# 평가의 effort·thinking 비교(이슈 18, OPEN-14): 같은 공급자가 thinking 종류를 바꿔 보낼 수 있다. 기본은 between_tools다.

def sent_bodies(**options):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=CITED)

    provider_with(handler, **options).generate(make_request())
    return sent[0]


def test_the_default_thinking_is_between_tools_with_the_configured_effort():
    body = sent_bodies()

    assert body["thinking"] == {"type": "between_tools"} and body["output_config"] == {"effort": "medium"}


def test_adaptive_thinking_can_be_requested_for_the_evaluation_without_extra_fields():
    body = sent_bodies(thinking="adaptive")

    assert body["thinking"] == {"type": "adaptive"}
    assert "fallbacks" not in body and "temperature" not in body


def test_an_unknown_thinking_type_is_refused_before_any_request():
    with pytest.raises(ValueError):
        provider_with(respond(), thinking="disabled")
