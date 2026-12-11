"""결정적 가짜 생성 공급자(시험, CI, 키 없는 fixture 모드). 네트워크를 쓰지 않는다(시스템 아키텍처 4.1, 9절 공급자 장애)."""

import threading

import pytest

from answers.providers.base import GenerationRequest, Outcome, SearchResultInput
from answers.providers.fake import FakeProvider


def make_request(question="발주 승인은 누가 하나요?"):
    return GenerationRequest(
        system="가상 시스템 프롬프트",
        prior_questions=[],
        question=question,
        results=[
            SearchResultInput(source="kh:chunk:1", title="가상 인사 규정", paragraphs=["휴가는 팀장에게 신청한다."]),
            SearchResultInput(
                source="kh:chunk:2",
                title="가상 구매 규정",
                paragraphs=["구매 절차를 따른다.", "발주 승인은 구매팀장이 한다."],
            ),
        ],
    )


def test_the_answer_cites_the_paragraph_that_shares_the_most_words_with_the_question():
    response = FakeProvider().generate(make_request())

    assert response.outcome is Outcome.OK
    (part,) = response.parts
    assert part.text == "발주 승인은 구매팀장이 한다."
    (citation,) = part.citations
    assert (citation.source, citation.search_result_index) == ("kh:chunk:2", 1)
    assert (citation.start_block_index, citation.end_block_index) == (1, 2)
    assert citation.cited_text == "발주 승인은 구매팀장이 한다."
    assert response.usage.input_tokens > 0 and response.usage.output_tokens > 0


def test_the_same_request_gives_the_same_answer():
    assert FakeProvider().generate(make_request()) == FakeProvider().generate(make_request())


def test_an_answer_with_no_results_is_empty():
    request = make_request()
    empty = GenerationRequest(request.system, request.prior_questions, request.question, [])

    assert FakeProvider().generate(empty).outcome is Outcome.EMPTY


@pytest.mark.parametrize(
    "behavior, outcome",
    [
        ("rate_limited", Outcome.RATE_LIMITED),
        ("timeout", Outcome.TIMEOUT),
        ("refused", Outcome.REFUSED),
        ("truncated", Outcome.TRUNCATED),
        ("empty", Outcome.EMPTY),
        ("invalid_request", Outcome.INVALID_REQUEST),
        ("error", Outcome.PROVIDER_ERROR),
    ],
)
def test_injected_failures_come_back_as_outcomes_not_exceptions(behavior, outcome):
    response = FakeProvider(behavior).generate(make_request())

    assert response.outcome is outcome
    assert response.parts == []


def test_an_unknown_behavior_is_rejected_when_the_provider_is_made():
    with pytest.raises(ValueError):
        FakeProvider("not-a-behavior")


def test_calls_and_requests_are_recorded():
    provider = FakeProvider()
    request = make_request()

    provider.generate(request)
    provider.generate(request)

    assert provider.calls == 2
    assert provider.requests == [request, request]


def test_the_gate_holds_the_call_until_it_is_opened():
    gate = threading.Event()
    provider = FakeProvider(gate=gate)
    done = threading.Event()

    def call():
        provider.generate(make_request())
        done.set()

    thread = threading.Thread(target=call)
    thread.start()
    assert provider.entered.wait(2)
    assert not done.wait(0.3)
    gate.set()
    assert done.wait(2)
    thread.join()


def test_a_delay_holds_the_call_for_that_long_so_stage_changes_are_visible_in_fixture_mode():
    import time

    started = time.monotonic()
    FakeProvider(delay=0.3).generate(make_request())

    assert time.monotonic() - started >= 0.3
