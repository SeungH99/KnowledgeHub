"""질의 처리 파이프라인(시스템 아키텍처 4.1~4.3, 6절, API 명세서 4절). 처리 스레드 본문을 같은 스레드에서 돌려 결과 상태·이벤트·저장을 확인한다.

공급자는 결정적 가짜(`FakeProvider`)이고 네트워크를 쓰지 않는다. 장애 주입(429, 시간 초과, 거절, 잘림, 빈 응답, 4xx, 5xx)에서 허용 근거 또는 중립 보류가
나오는지(KH04), 상한 도달 뒤 송신이 0회인지(OP01)를 상태 표(4.2)대로 본다.
"""

import pytest
from django.utils import timezone

from answers.models import DailySpend, GenerationCall, InProgressQuery, QueryRecord, SpendReservation
from answers.providers.fake import FakeProvider
from conversations.models import Turn
from organizations.models import Role
from tests.factories import make_org
from tests.query_helpers import make_subject, result_of, run_query, stored_turn
from tests.search_helpers import make_indexed_document

pytestmark = pytest.mark.django_db

QUESTION = "발주 승인은 누가 하나요?"
APPROVAL = "발주 승인은 구매팀장이 한다."
WITHHELD_MESSAGE = "현재 접근 가능한 자료에서 답변의 근거를 확인하지 못했습니다"


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def subject(org):
    return make_subject(org)


@pytest.fixture
def corpus(org):
    document, version, job, chunks = make_indexed_document(org, texts=["구매 절차를 따른다.", APPROVAL, "휴가는 팀장에게 신청한다."])
    return document, chunks


def stage_names(events):
    return [data["stage"] for name, data in events if name == "stage"]


def test_an_answered_query_streams_three_stages_then_a_result_with_a_verified_citation(subject, corpus):
    document, chunks = corpus
    provider = FakeProvider()

    job, events = run_query(subject, QUESTION, provider)

    assert [name for name, _ in events] == ["stage", "stage", "stage", "result"]
    assert stage_names(events) == ["searching", "generating", "verifying"]
    assert [data["label"] for name, data in events if name == "stage"] == ["근거 검색", "답변 작성", "인용 확인"]
    _, result = result_of(events)
    assert (result["status"], result["reason"], result["message"]) == ("answered", "GENERATED", None)
    assert result["retrieval_path"] == "hybrid" and result["decided_at"].endswith("Z")
    (citation,) = result["citations"]
    assert citation["id"] == "c1" and citation["document"]["title"] == document.title
    assert citation["paragraphs"][0]["text"] == APPROVAL
    assert result["evidence"] == []
    assert result["answer"]["blocks"] == [{"text": APPROVAL, "citation_ids": ["c1"]}]
    assert provider.calls == 1


def test_the_answer_is_stored_on_the_turn_and_the_query_record_has_the_sent_chunks_only(subject, corpus):
    _, chunks = corpus
    provider = FakeProvider()

    job, events = run_query(subject, QUESTION, provider)

    _, result = result_of(events)
    turn = stored_turn(job)
    record = QueryRecord.objects.get()
    sent = [chunk_id for chunk_id in [item for item in turn.used_chunk_ids]]
    assert (turn.status, turn.result_status, turn.reason) == ("done", "answered", "GENERATED")
    assert str(turn.query_record_id) == result["query_id"] == str(record.id)
    assert turn.answer_blocks == result["answer"]["blocks"]
    assert turn.cited_chunk_ids == [chunks[1].id]
    assert set(sent) == {chunk.id for chunk in chunks}  # 새 후보가 모두 모델에 보내졌다
    assert record.used_chunk_ids == turn.used_chunk_ids
    assert (record.status, record.retrieval_path, record.user_id) == ("ANSWERED", "HYBRID", subject.user_id)
    assert record.request_id == "req-test"
    # 모델에 보낸 청크 순서가 요청의 search_result 순서이고 used_chunk_ids의 순서다.
    assert [result.source for result in provider.requests[0].results] == [f"kh:chunk:{chunk_id}" for chunk_id in turn.used_chunk_ids]


def test_the_generation_call_records_the_usage_and_the_spend_is_settled_to_the_actual_cost(subject, corpus):
    run_query(subject, QUESTION, FakeProvider())

    call = GenerationCall.objects.get()
    assert (call.outcome, call.requested_model, call.response_model) == ("OK", "claude-sonnet-5-5", "claude-sonnet-5-5")
    assert call.input_tokens > 0 and call.output_tokens > 0
    assert 0 < call.cost_actual < call.cost_reserved
    assert call.provider_response_id and call.session_ref is None
    day = DailySpend.objects.get()
    assert (day.reserved_amount, day.settled_amount) == (0, call.cost_actual)
    assert not SpendReservation.objects.exists()


def test_the_in_progress_row_is_gone_when_the_query_ends(subject, corpus):
    run_query(subject, QUESTION, FakeProvider())

    assert not InProgressQuery.objects.exists()


@pytest.mark.parametrize(
    "behavior, reason, outcome",
    [
        ("rate_limited", "PROVIDER_RATE_LIMITED", "RATE_LIMITED"),
        ("timeout", "PROVIDER_TIMEOUT", "TIMEOUT"),
        ("refused", "PROVIDER_REFUSED", "REFUSED"),
        ("truncated", "PROVIDER_TRUNCATED", "TRUNCATED"),
        ("empty", "PROVIDER_EMPTY", "EMPTY"),
        ("invalid_request", "PROVIDER_INVALID_REQUEST", "INVALID_REQUEST"),
        ("error", "PROVIDER_ERROR", "PROVIDER_ERROR"),
    ],
)
def test_a_provider_failure_gives_evidence_only_with_the_allowed_chunks_and_a_counted_call(subject, corpus, behavior, reason, outcome):
    _, chunks = corpus

    job, events = run_query(subject, QUESTION, FakeProvider(behavior))

    name, result = result_of(events)
    assert name == "result"
    assert (result["status"], result["reason"]) == ("evidence_only", reason)
    assert result["answer"] is None and result["citations"] == [] and result["message"]
    assert {item["chunk_id"] for item in result["evidence"]} <= {str(chunk.id) for chunk in chunks}
    assert len(result["evidence"]) >= 1
    assert GenerationCall.objects.get().outcome == outcome
    turn = stored_turn(job)
    assert (turn.status, turn.result_status, turn.reason) == ("done", "evidence_only", reason)
    assert QueryRecord.objects.get().status == "EVIDENCE_ONLY"
    assert not InProgressQuery.objects.exists()


@pytest.mark.parametrize("behavior", ["uncited", "wrong_source", "wrong_text", "wrong_range", "out_of_range"])
def test_a_failed_citation_check_gives_evidence_only_and_no_answer_text(subject, corpus, behavior):
    job, events = run_query(subject, QUESTION, FakeProvider(behavior))

    _, result = result_of(events)
    assert (result["status"], result["reason"]) == ("evidence_only", "CITATION_CHECK_FAILED")
    assert result["answer"] is None and result["citations"] == [] and result["evidence"]
    assert stored_turn(job).answer_blocks is None
    assert GenerationCall.objects.get().outcome == "CITATION_REJECTED"


def test_an_answer_with_no_verified_citation_is_withheld(subject, corpus):
    job, events = run_query(subject, QUESTION, FakeProvider("connector_only"))

    _, result = result_of(events)
    assert (result["status"], result["reason"], result["message"]) == ("withheld", "NO_ALLOWED_EVIDENCE", WITHHELD_MESSAGE)
    assert result["answer"] is None and result["citations"] == [] and result["evidence"] == []
    assert QueryRecord.objects.get().status == "WITHHELD"
    assert GenerationCall.objects.get().outcome == "CITATION_REJECTED"


def test_nothing_the_user_may_read_is_withheld_without_calling_the_provider(org, subject):
    provider = FakeProvider()

    job, events = run_query(subject, QUESTION, provider)

    _, result = result_of(events)
    assert (result["status"], result["reason"], result["message"]) == ("withheld", "NO_ALLOWED_EVIDENCE", WITHHELD_MESSAGE)
    assert result["answer"] is None and result["citations"] == [] and result["evidence"] == []
    assert stage_names(events) == ["searching"]
    assert provider.calls == 0
    assert not GenerationCall.objects.exists() and not DailySpend.objects.exists()
    record = QueryRecord.objects.get()
    assert (record.status, record.used_chunk_ids) == ("WITHHELD", [])
    assert stored_turn(job).used_chunk_ids == []


@pytest.fixture
def no_call(subject, corpus):
    """Claude를 부르지 않고 근거 전용으로 닫혀야 하는 경우의 공통 단언."""

    def check(events, provider, reason, job, existing_calls=0):
        _, result = result_of(events)
        assert (result["status"], result["reason"]) == ("evidence_only", reason)
        assert result["answer"] is None and result["evidence"] and result["message"]
        assert stage_names(events) == ["searching"]
        assert provider.calls == 0
        assert GenerationCall.objects.count() == existing_calls  # 호출하지 않은 경우는 행을 만들지 않는다
        assert stored_turn(job).used_chunk_ids == []  # 보낸 청크가 없다
        assert QueryRecord.objects.get(pk=stored_turn(job).query_record_id).used_chunk_ids == []

    return check


def test_the_generation_flag_off_gives_evidence_only_without_a_call(settings, subject, corpus, no_call):
    settings.GENERATION_ENABLED = False
    provider = FakeProvider()

    job, events = run_query(subject, QUESTION, provider)

    no_call(events, provider, "GENERATION_DISABLED", job)
    assert not DailySpend.objects.exists()


def test_an_anthropic_backend_without_a_key_gives_evidence_only_without_a_call(settings, subject, corpus, no_call):
    settings.GENERATION_BACKEND = "anthropic"
    settings.ANTHROPIC_API_KEY = ""

    job, events = run_query(subject, QUESTION, None)

    _, result = result_of(events)
    assert (result["status"], result["reason"]) == ("evidence_only", "PROVIDER_NOT_CONFIGURED")
    assert result["evidence"] and not GenerationCall.objects.exists()


def test_the_daily_cap_gives_evidence_only_without_a_call_and_without_a_new_generation_row(settings, subject, corpus, no_call):
    settings.GENERATION_DAILY_CAP_MICRO_USD = 1
    provider = FakeProvider()

    job, events = run_query(subject, QUESTION, provider)

    no_call(events, provider, "DAILY_SPEND_CAP_REACHED", job)
    assert not SpendReservation.objects.exists()


def test_a_demo_visit_over_its_session_limit_gets_evidence_only_without_a_call(settings, org, corpus, no_call):
    from conversations.subject import Subject
    from tests.answers_helpers import make_generation_call, make_query_record
    from tests.conversation_helpers import make_member, make_visit
    from answers.generation import session_ref_of

    settings.DEMO_SESSION_GENERATION_LIMIT = 2
    user, _ = make_member(org, Role.DEMO)
    visit = make_visit(org, user)
    record = make_query_record(org, user)
    for _ in range(2):
        make_generation_call(record, session_ref=session_ref_of(visit.id))
    provider = FakeProvider()

    job, events = run_query(Subject(org.id, user.id, visit.id), QUESTION, provider)

    no_call(events, provider, "SESSION_QUOTA_REACHED", job, existing_calls=2)


def test_a_demo_call_is_counted_under_the_session_reference_of_its_visit(org, corpus):
    from conversations.subject import Subject
    from tests.conversation_helpers import make_member, make_visit
    from answers.generation import session_ref_of

    user, _ = make_member(org, Role.DEMO)
    visit = make_visit(org, user)

    run_query(Subject(org.id, user.id, visit.id), QUESTION, FakeProvider())

    call = GenerationCall.objects.get()
    assert call.session_ref == session_ref_of(visit.id)
    assert str(visit.id) not in call.session_ref  # 방문 ID 자체가 아니라 해시다


def test_a_search_failure_ends_with_an_error_event_and_a_failed_turn_and_no_record(monkeypatch, subject, corpus):
    from config.api_exceptions import ProblemError

    def fail(*args, **kwargs):
        raise ProblemError("SEARCH_UNAVAILABLE")

    monkeypatch.setattr("answers.service.candidates", fail)
    provider = FakeProvider()

    job, events = run_query(subject, QUESTION, provider)

    name, data = result_of(events)
    assert name == "error"
    assert set(data) == {"code", "request_id", "title", "detail"}
    assert (data["code"], data["request_id"]) == ("SEARCH_UNAVAILABLE", "req-test")
    turn = stored_turn(job)
    assert (turn.status, turn.question, turn.result_status) == ("failed", QUESTION, None)
    assert provider.calls == 0 and not QueryRecord.objects.exists()
    assert not InProgressQuery.objects.exists()


def test_an_unexpected_exception_ends_with_one_internal_error_event_a_failed_turn_and_a_settled_reservation(subject, corpus):
    class Broken(FakeProvider):
        def generate(self, request):
            raise RuntimeError("공급자 어댑터 버그")

    job, events = run_query(subject, QUESTION, Broken())

    assert [name for name, _ in events].count("error") == 1 and events[-1][0] == "error"
    assert events[-1][1]["code"] == "INTERNAL_ERROR"
    assert "공급자 어댑터 버그" not in str(events[-1][1])  # 예외 문구를 응답에 싣지 않는다
    turn = stored_turn(job)
    assert (turn.status, turn.reason) == ("failed", "INTERNAL_ERROR")
    day = DailySpend.objects.get()
    assert day.reserved_amount == 0 and day.settled_amount > 0  # 불확실한 호출은 예약액으로 정산한다(안전한 방향)
    assert not SpendReservation.objects.exists() and not InProgressQuery.objects.exists()
    assert not QueryRecord.objects.exists()


@pytest.mark.parametrize(
    "behavior, charged",
    [
        ("rate_limited", False),  # 공급자가 생성 전에 거절한 응답(429, 4xx)은 과금되지 않는다
        ("invalid_request", False),
        ("timeout", True),  # 요청이 닿았을 수 있는 실패는 예약액 전부로 정산한다(보수적)
        ("error", True),
        ("refused", True),
        ("truncated", True),
        ("empty", True),
    ],
)
def test_a_failure_without_usage_is_settled_at_the_reservation_only_when_it_may_have_been_billed(subject, corpus, behavior, charged):
    run_query(subject, QUESTION, FakeProvider(behavior))

    call = GenerationCall.objects.get()
    assert call.cost_actual == (call.cost_reserved if charged else 0)
    day = DailySpend.objects.get()
    assert (day.reserved_amount, day.settled_amount) == (0, call.cost_actual)


def test_the_settlement_follows_the_possibly_billed_flag_and_usage_not_the_outcome_name(subject, corpus):
    from answers.providers.base import Outcome, ProviderResponse, Usage

    class Scripted(FakeProvider):
        def __init__(self, response):
            super().__init__()
            self.response = response

        def generate(self, request):
            return self.response

    run_query(subject, QUESTION, Scripted(ProviderResponse(Outcome.PROVIDER_ERROR, possibly_billed=True)))  # 5xx 또는 재시도 중 앞 시도가 과금됐을 수 있음
    run_query(subject, QUESTION, Scripted(ProviderResponse(Outcome.RATE_LIMITED, possibly_billed=True)))  # 시간 초과 뒤 재시도가 429
    run_query(subject, QUESTION, Scripted(ProviderResponse(Outcome.RATE_LIMITED, possibly_billed=False)))
    run_query(subject, QUESTION, Scripted(ProviderResponse(Outcome.REFUSED, usage=Usage(10, 2), possibly_billed=True)))  # 사용량을 알면 그 값

    amounts = list(GenerationCall.objects.order_by("created_at", "id").values_list("outcome", "cost_actual", "cost_reserved"))
    by_outcome = {}
    for outcome, actual, reserved in amounts:
        by_outcome.setdefault(outcome, []).append((actual, reserved))
    assert [actual == reserved for actual, reserved in by_outcome["PROVIDER_ERROR"]] == [True]
    assert sorted(actual == reserved for actual, reserved in by_outcome["RATE_LIMITED"]) == [False, True]
    assert by_outcome["REFUSED"][0][0] == 10 * 2 + 2 * 10  # 입력 10토큰 x $2 + 출력 2토큰 x $10 (마이크로 달러)


def test_the_turn_scope_is_stored_with_the_pending_turn_and_the_query_runs_inside_the_folder(org, subject):
    from tests.factories import make_folder

    inside_folder = make_folder(org)
    _, _, _, inside = make_indexed_document(org, inside_folder, texts=[APPROVAL])
    make_indexed_document(org, texts=["폴더 밖 근거 문단입니다."])
    provider = FakeProvider()

    job, events = run_query(subject, QUESTION, provider, scope_folder_id=inside_folder.id)

    _, result = result_of(events)
    assert result["status"] == "answered"
    assert [item.source for item in provider.requests[0].results] == [f"kh:chunk:{inside[0].id}"]
    from conversations.models import TurnScope

    assert TurnScope.objects.get(turn_id=job.turn_id).folder_id == inside_folder.id
    assert Turn.objects.get(pk=job.turn_id).used_chunk_ids == [inside[0].id]


def test_deleting_the_conversation_during_generation_keeps_the_record_and_the_result_but_no_turn(subject, corpus):
    from conversations.services import delete_conversation

    class Deleting(FakeProvider):
        def generate(self, request):
            delete_conversation(subject, job_box[0].conversation_id)
            return super().generate(request)

    job_box = []
    provider = Deleting()
    from answers.service import process_query, start_query

    job = start_query(subject, question=QUESTION, conversation=None, scope_folder_id=None, client_ip="10.0.0.1", request_id="req-test")
    job_box.append(job)
    events = []
    process_query(job, lambda name, data: events.append((name, data)), provider=provider)

    _, result = result_of(events)
    assert result["status"] == "answered"  # 응답은 그대로 나가지만 저장된 턴은 없다
    assert Turn.objects.count() == 0
    assert QueryRecord.objects.count() == 1 and GenerationCall.objects.count() == 1
    day = DailySpend.objects.get()
    assert day.reserved_amount == 0 and day.settled_amount > 0
    assert not InProgressQuery.objects.exists()


def test_a_conversation_deleted_before_the_search_still_ends_with_a_result_and_a_record(subject, corpus):
    from answers.service import process_query, start_query
    from conversations.services import delete_conversation

    job = start_query(subject, question=QUESTION, conversation=None, scope_folder_id=None, client_ip="10.0.0.1", request_id="req-test")
    assert delete_conversation(subject, job.conversation_id)  # start_query와 검색 사이에 대화가 지워졌다
    events = []

    process_query(job, lambda name, data: events.append((name, data)), provider=FakeProvider())

    name, result = result_of(events)
    assert name == "result" and result["status"] == "answered"
    assert Turn.objects.count() == 0 and QueryRecord.objects.count() == 1
    assert not InProgressQuery.objects.exists()
    assert DailySpend.objects.get().reserved_amount == 0
