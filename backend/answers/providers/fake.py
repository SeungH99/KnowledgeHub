"""결정적 가짜 생성 공급자(시험, CI, 키 없는 fixture 모드). 네트워크를 쓰지 않는다.

기본 동작은 질문과 낱말을 가장 많이 공유하는 문단 하나를 그대로 인용한 답이다(같은 입력이면 늘 같은 답). 시험은 `behavior`로 공급자 장애
(429, 시간 초과, 거절, 잘림, 빈 응답, 4xx, 5xx)와 잘못된 인용을 주입하고, `gate`로 호출을 세워 둔 채 생성 중 철회·삭제·끊김을 만든다.
"""

import threading
import time

from answers.providers.base import Citation, Outcome, ProviderResponse, TextPart, Usage

FAILURES = {
    "rate_limited": Outcome.RATE_LIMITED,
    "timeout": Outcome.TIMEOUT,
    "refused": Outcome.REFUSED,
    "truncated": Outcome.TRUNCATED,
    "empty": Outcome.EMPTY,
    "invalid_request": Outcome.INVALID_REQUEST,
    "error": Outcome.PROVIDER_ERROR,
}
UNBILLED_FAILURES = ("rate_limited", "invalid_request")
# 대조가 걸러야 하는 잘못된 답: 인용 있는 문장 뒤의 인용 없는 주장 문장, 보낸 적 없는 출처, 문단과 다른 인용 본문, 범위를 벗어난 문단 번호, 연결 문구뿐인 답(검증된 인용 0개).
BAD_ANSWERS = ("uncited", "wrong_source", "wrong_text", "wrong_range", "out_of_range", "connector_only")
BEHAVIORS = ("answer", *FAILURES, *BAD_ANSWERS)

MODEL = "claude-sonnet-5-5"


def _words(text):
    return set(text.split())


def _best_paragraph(request):
    """(결과 번호, 문단 번호). 질문과 낱말을 가장 많이 공유하는 문단이고 같으면 앞의 것이다."""
    question = _words(request.question)
    best, best_score = None, -1
    for result_index, result in enumerate(request.results):
        for block_index, paragraph in enumerate(result.paragraphs):
            score = len(question & _words(paragraph))
            if score > best_score:
                best, best_score = (result_index, block_index), score
    return best


class FakeProvider:
    def __init__(self, behavior="answer", gate=None, delay=0.0):
        if behavior not in BEHAVIORS:
            raise ValueError(f"알 수 없는 가짜 공급자 동작입니다: {behavior!r}")
        self.behavior = behavior
        self.gate = gate
        self.delay = delay  # 키 없는 fixture 모드에서 단계 전환이 눈에 보이도록 호출을 늦춘다(KH_FAKE_GENERATION_DELAY_SECONDS)
        self.entered = threading.Event()  # 호출이 들어오면 켠다(시험이 gate를 열기 전에 호출 중임을 안다)
        self.calls = 0
        self.requests = []
        self._lock = threading.Lock()

    def generate(self, request):
        with self._lock:
            self.calls += 1
            self.requests.append(request)
        self.entered.set()
        if self.delay:
            time.sleep(self.delay)
        if self.gate is not None:
            self.gate.wait(10)
        if self.behavior in FAILURES:
            # 실제 공급자처럼 사용량을 모르는 실패다. 생성 전에 거절된 429·4xx만 과금되지 않는다(`possibly_billed=False`).
            return ProviderResponse(FAILURES[self.behavior], possibly_billed=self.behavior not in UNBILLED_FAILURES)
        if not request.results:
            return ProviderResponse(Outcome.EMPTY)
        return self._answer(request)

    def _answer(self, request):
        result_index, block_index = _best_paragraph(request)
        result = request.results[result_index]
        text = result.paragraphs[block_index]
        citation = Citation(result.source, text, result_index, block_index, block_index + 1)
        if self.behavior == "connector_only":
            return ProviderResponse(Outcome.OK, [TextPart("\n\n")], Usage(10, 2), response_id=f"fake-{self.calls}", response_model=MODEL)
        extra = []
        if self.behavior == "uncited":
            # 인용 있는 문장 뒤에 인용 없는 주장 문장이 붙은 답(응답 전체에 인용이 없으면 이슈 42부터 중립 보류라 이 모양으로 둔다).
            part = TextPart(text, [citation])
            extra = [TextPart("이 문장은 어느 문서도 인용하지 않는 덧붙임 주장입니다.")]
        elif self.behavior == "wrong_source":
            part = TextPart(text, [Citation("kh:chunk:00000000-0000-4000-8000-000000000000", text, result_index, block_index, block_index + 1)])
        elif self.behavior == "wrong_text":
            part = TextPart(text, [Citation(result.source, text + " (바뀜)", result_index, block_index, block_index + 1)])
        elif self.behavior == "wrong_range":
            part = TextPart(text, [Citation(result.source, text, result_index, block_index + 1, block_index + 2)])
        elif self.behavior == "out_of_range":
            part = TextPart(text, [Citation(result.source, text, len(request.results), block_index, block_index + 1)])
        else:
            part = TextPart(text, [citation])
        usage = Usage(input_tokens=sum(len(p) for r in request.results for p in r.paragraphs) + len(request.question), output_tokens=len(text))
        return ProviderResponse(Outcome.OK, [part, *extra], usage, response_id=f"fake-{self.calls}", response_model=MODEL)
