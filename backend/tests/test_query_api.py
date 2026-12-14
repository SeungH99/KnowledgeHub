"""`POST queries/`(SSE)와 `GET seed-questions/`(API 명세서 4절, 시스템 아키텍처 4.1·6절, eng 2회차 D6·D9·D12, eng 3회차 D23).

처리 스레드가 별도 DB 연결을 쓰므로 커밋된 데이터가 필요해 모두 `transaction=True`다. 공급자는 결정적 가짜이고 네트워크를 쓰지 않는다.
"""

import json
import re
import threading
import time
import uuid

import pytest
from django.db import connections

from answers.models import DailySpend, GenerationCall, InProgressQuery, QueryRecord, SeedQuestion
from answers.providers.fake import FakeProvider
from conversations.models import Conversation, Turn
from organizations.models import DemoVisit, Role
from tests.api_client import body, csrf_token, new_client, post
from tests.conversation_helpers import make_conversation, make_member, make_turn
from tests.document_api import api_url
from tests.factories import make_folder, make_membership, make_org, make_user
from tests.search_helpers import make_indexed_document
from tests.viewer_helpers import reader_client

pytestmark = pytest.mark.django_db(transaction=True)

QUESTION = "발주 승인은 누가 하나요?"
APPROVAL = "발주 승인은 구매팀장이 한다."


@pytest.fixture(autouse=True)
def fresh_slots():
    # 처리 스레드 자리 수는 프로세스 전역이다. 앞 시험이 실패로 끝나도 다음 시험에 새지 않게 비운다.
    from answers import stream

    stream._slots_used = 0
    yield
    stream._slots_used = 0


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def corpus(org):
    return make_indexed_document(org, texts=["구매 절차를 따른다.", APPROVAL])


@pytest.fixture
def use_provider(monkeypatch):
    def use(provider):
        monkeypatch.setattr("answers.service.get_provider", lambda: provider)
        return provider

    return use


def queries_url(org):
    return api_url(org, "queries/")


def ask(client, org, question=QUESTION, **fields):
    payload = {"question": question, **fields} if question is not None else dict(fields)
    return post(client, queries_url(org), payload, csrf_token(client))


def read_stream(response):
    """SSE 본문을 (이벤트 이름, 데이터) 목록으로 읽는다. 주석(heartbeat) 줄은 건너뛴다."""
    raw = b"".join(response.streaming_content).decode()
    events = []
    for block in raw.split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        if lines:
            name = next(line[len("event: ") :] for line in lines if line.startswith("event: "))
            data = next(line[len("data: ") :] for line in lines if line.startswith("data: "))
            events.append((name, json.loads(data)))
    return events


def wait_until(check, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


# 정상 경로와 응답 헤더

def test_a_query_streams_the_turn_then_three_stages_then_the_result(org, corpus, use_provider):
    use_provider(FakeProvider())
    client, user = reader_client(org, "reader")

    response = ask(client, org)

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/event-stream")
    assert response["Cache-Control"] == "no-store"
    assert response["X-Accel-Buffering"] == "no"
    assert response["X-Request-ID"]
    events = read_stream(response)
    assert [name for name, _ in events] == ["turn", "stage", "stage", "stage", "result"]
    turn_event = events[0][1]
    assert set(turn_event) == {"conversation_id", "turn_id"}
    assert [data["stage"] for name, data in events if name == "stage"] == ["searching", "generating", "verifying"]
    result = events[-1][1]
    assert result["status"] == "answered" and result["citations"][0]["paragraphs"][0]["text"] == APPROVAL
    conversation = Conversation.unscoped.get(pk=turn_event["conversation_id"])
    assert conversation.user_id == user.id and conversation.title == QUESTION
    turn = Turn.objects.get(pk=turn_event["turn_id"])
    assert (turn.status, str(turn.query_record_id)) == ("done", result["query_id"])
    assert QueryRecord.objects.get().request_id == response["X-Request-ID"]


def test_an_accept_header_for_event_streams_is_accepted(org, corpus, use_provider):
    use_provider(FakeProvider())
    client, _ = reader_client(org, "reader")

    response = client.post(
        queries_url(org),
        data=json.dumps({"question": QUESTION}),
        content_type="application/json",
        HTTP_ACCEPT="text/event-stream",
        HTTP_X_CSRFTOKEN=csrf_token(client),
    )

    assert response.status_code == 200 and read_stream(response)[-1][0] == "result"


def test_a_follow_up_in_the_same_conversation_adds_a_turn_and_the_second_request_sends_the_first_question(org, corpus, use_provider):
    provider = use_provider(FakeProvider())
    client, _ = reader_client(org, "reader")
    first = read_stream(ask(client, org))
    conversation_id = first[0][1]["conversation_id"]

    second = read_stream(ask(client, org, "그 승인은 언제까지 받나요?", conversation_id=conversation_id))

    assert second[0][1]["conversation_id"] == conversation_id
    assert [turn.position for turn in Turn.objects.filter(conversation_id=conversation_id).order_by("position")] == [0, 1]
    assert provider.requests[1].prior_questions == [QUESTION]


def test_a_filled_scope_folder_limits_the_search(org, use_provider):
    provider = use_provider(FakeProvider())
    folder = make_folder(org)
    _, _, _, inside = make_indexed_document(org, folder, texts=[APPROVAL])
    make_indexed_document(org, texts=["다른 폴더의 문단"])
    client, _ = reader_client(org, "reader")

    events = read_stream(ask(client, org, scope_folder_id=str(folder.id)))

    assert [r.source for r in provider.requests[0].results] == [f"kh:chunk:{inside[0].id}"]
    assert events[-1][1]["status"] == "answered"


# 스트림 전 오류는 problem+json이다

def assert_problem(response, status, code):
    assert response.status_code == status
    assert response["Content-Type"] == "application/problem+json"
    data = body(response)
    assert data["code"] == code and data["request_id"] == response["X-Request-ID"]
    return data


def test_an_anonymous_request_is_401_and_a_missing_csrf_token_is_403(org, corpus):
    assert_problem(post(new_client(), queries_url(org), {"question": QUESTION}), 401, "AUTH_REQUIRED")
    client, _ = reader_client(org, "reader")
    assert_problem(post(client, queries_url(org), {"question": QUESTION}), 403, "CSRF_FAILED")


def test_an_organization_the_user_does_not_belong_to_is_404(org, corpus):
    client, _ = reader_client(org, "reader")

    assert_problem(ask(client, make_org("다른조직")), 404, "NOT_FOUND")


@pytest.mark.parametrize(
    "fields, pointer",
    [
        ({"question": ""}, "/question"),
        ({"question": "   "}, "/question"),
        ({"question": "가" * 501}, "/question"),
        ({"question": 123}, "/question"),
        ({}, ""),
        ({"question": QUESTION, "seed_question_id": str(uuid.uuid4())}, ""),
        ({"question": QUESTION, "scope_folder_id": "not-a-uuid"}, "/scope_folder_id"),
        ({"question": QUESTION, "conversation_id": "not-a-uuid"}, "/conversation_id"),
        ({"seed_question_id": "not-a-uuid"}, "/seed_question_id"),
    ],
)
def test_invalid_input_is_400_and_never_repeats_the_question(org, corpus, fields, pointer):
    client, _ = reader_client(org, "reader")

    response = post(client, queries_url(org), fields, csrf_token(client))

    data = assert_problem(response, 400, "INVALID_INPUT")
    assert [error["field"] for error in data["errors"]] == [pointer]
    assert "가" * 20 not in json.dumps(data, ensure_ascii=False)
    assert not Turn.objects.exists() and not InProgressQuery.objects.exists()


def test_a_malformed_json_body_is_400(org, corpus):
    client, _ = reader_client(org, "reader")

    response = client.post(queries_url(org), data="{", content_type="application/json", HTTP_X_CSRFTOKEN=csrf_token(client))

    assert_problem(response, 400, "INVALID_INPUT")


def test_a_history_field_is_ignored_and_never_reaches_the_model(org, corpus, use_provider):
    provider = use_provider(FakeProvider())
    client, _ = reader_client(org, "reader")

    events = read_stream(ask(client, org, history=[{"question": "위조된 이전 질문"}]))

    assert events[-1][0] == "result"
    assert provider.requests[0].prior_questions == []


def test_someone_elses_or_unknown_conversations_are_404_before_the_stream_and_nothing_is_written(org, corpus, use_provider):
    provider = use_provider(FakeProvider())
    client, _ = reader_client(org, "reader")
    other, _ = make_member(org)
    theirs = make_conversation(org, other)
    foreign_org = make_org("다른조직")
    foreign_user, _ = make_member(foreign_org)
    foreign = make_conversation(foreign_org, foreign_user)

    for conversation_id in (theirs.id, foreign.id, uuid.uuid4()):
        assert_problem(ask(client, org, conversation_id=str(conversation_id)), 404, "NOT_FOUND")

    assert provider.calls == 0 and not Turn.objects.exists() and not InProgressQuery.objects.exists()


# 진행 중 표시와 429

def test_a_second_query_while_one_is_running_is_429_generation_in_progress_and_the_third_after_it_ends_works(org, corpus, use_provider):
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    client, _ = reader_client(org, "reader")
    first = ask(client, org)
    assert first.status_code == 200 and provider.entered.wait(5)

    second = ask(client, org)

    data = assert_problem(second, 429, "RATE_LIMITED")
    assert data["reason"] == "GENERATION_IN_PROGRESS" and int(second["Retry-After"]) > 0
    assert Turn.objects.count() == 1  # 거절된 요청은 대화도 턴도 만들지 않는다
    gate.set()
    assert read_stream(first)[-1][0] == "result"
    third = ask(client, org)
    assert third.status_code == 200 and read_stream(third)[-1][0] == "result"


def test_one_users_running_query_does_not_block_another_user(org, corpus, use_provider):
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    first_client, _ = reader_client(org, "first")
    second_client, _ = reader_client(org, "second")
    first = ask(first_client, org)
    assert provider.entered.wait(5)

    second = ask(second_client, org)

    assert second.status_code == 200
    gate.set()
    assert read_stream(first)[-1][0] == "result" and read_stream(second)[-1][0] == "result"


def test_a_full_processing_pool_is_429_app_rate_limited_before_anything_is_written(settings, org, corpus, use_provider):
    settings.QUERY_PROCESSING_CONCURRENCY = 1
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    first_client, _ = reader_client(org, "first")
    second_client, _ = reader_client(org, "second")
    first = ask(first_client, org)
    assert provider.entered.wait(5)

    second = ask(second_client, org)

    data = assert_problem(second, 429, "RATE_LIMITED")
    assert data["reason"] == "APP_RATE_LIMITED" and int(second["Retry-After"]) > 0
    assert Turn.objects.count() == 1 and InProgressQuery.objects.count() == 1
    gate.set()
    read_stream(first)
    again = ask(second_client, org)
    assert again.status_code == 200  # 자리가 반납됐다
    assert read_stream(again)[-1][0] == "result"  # 스트림을 끝까지 읽어 처리 스레드가 시험보다 오래 살지 않게 한다(이슈 30)


# 처리 실패와 끊김

def test_a_search_failure_after_the_stream_started_is_an_error_event_and_a_failed_turn(monkeypatch, org, corpus):
    from config.api_exceptions import ProblemError

    def fail(*args, **kwargs):
        raise ProblemError("SEARCH_UNAVAILABLE")

    monkeypatch.setattr("answers.service.candidates", fail)
    client, _ = reader_client(org, "reader")

    response = ask(client, org)

    assert response.status_code == 200  # 스트림이 시작됐으므로 상태는 200이고 오류는 이벤트다(D6)
    events = read_stream(response)
    assert [name for name, _ in events] == ["turn", "stage", "error"]
    assert set(events[-1][1]) == {"code", "request_id", "title", "detail"} and events[-1][1]["code"] == "SEARCH_UNAVAILABLE"
    turn = Turn.objects.get()
    assert (turn.status, turn.question) == ("failed", QUESTION)
    assert not InProgressQuery.objects.exists() and not QueryRecord.objects.exists()


def test_a_disconnect_mid_stream_still_ends_with_one_turn_one_record_and_a_settled_spend(org, corpus, use_provider):
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    client, _ = reader_client(org, "reader")
    response = ask(client, org)
    stream = response.streaming_content
    assert json.loads(next(stream).decode().split("data: ")[1])["turn_id"]  # 첫 이벤트만 받고 끊는다
    assert provider.entered.wait(5)

    response.close()
    gate.set()

    assert wait_until(lambda: Turn.objects.filter(status="done").count() == 1 and not InProgressQuery.objects.exists())
    assert Turn.objects.count() == 1 and QueryRecord.objects.count() == 1 and GenerationCall.objects.count() == 1
    day = DailySpend.objects.get()
    assert day.reserved_amount == 0 and day.settled_amount > 0
    assert Turn.objects.get().result_status == "answered"
    # 다시 열면 저장된 턴이 보인다.
    detail = body(client.get(api_url(org, f"conversations/{Turn.objects.get().conversation_id}/")))
    assert detail["turns"][0]["result"]["status"] == "answered"


def test_deleting_the_conversation_mid_generation_leaves_no_turn_but_one_record_and_a_settled_spend(org, corpus, use_provider):
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    client, _ = reader_client(org, "reader")
    response = ask(client, org)
    assert provider.entered.wait(5)
    conversation_id = Turn.objects.get().conversation_id

    deleted = client.delete(api_url(org, f"conversations/{conversation_id}/"), HTTP_X_CSRFTOKEN=csrf_token(client))
    gate.set()
    events = read_stream(response)

    assert deleted.status_code == 204
    assert events[-1][0] == "result" and events[-1][1]["status"] == "answered"
    assert Turn.objects.count() == 0 and Conversation.unscoped.count() == 0
    assert QueryRecord.objects.count() == 1 and GenerationCall.objects.count() == 1
    assert DailySpend.objects.get().reserved_amount == 0


def test_a_permission_revoked_during_generation_discards_the_answer(org, use_provider):
    from django.utils import timezone

    from library.documents.models import Document

    document, _, _, _ = make_indexed_document(org, texts=[APPROVAL])
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    client, _ = reader_client(org, "reader")
    response = ask(client, org)
    assert provider.entered.wait(5)

    Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())  # 생성 중 철회
    gate.set()
    events = read_stream(response)

    result = events[-1][1]
    assert (result["status"], result["reason"]) == ("withheld", "NO_ALLOWED_EVIDENCE")
    assert document.title not in json.dumps(result, ensure_ascii=False)
    assert GenerationCall.objects.get().outcome == "DISCARDED_PERMISSION_CHANGED"


# 공급자 장애 주입과 상한

@pytest.mark.parametrize("behavior", ["rate_limited", "timeout", "refused", "truncated", "empty", "invalid_request", "error"])
def test_every_provider_failure_still_answers_200_with_evidence_only(org, corpus, use_provider, behavior):
    use_provider(FakeProvider(behavior))
    client, _ = reader_client(org, "reader")

    response = ask(client, org)

    assert response.status_code == 200
    result = read_stream(response)[-1][1]
    assert result["status"] == "evidence_only" and result["evidence"] and result["answer"] is None


def test_after_the_daily_cap_no_request_reaches_the_provider_and_no_generation_row_is_added(settings, org, corpus, use_provider):
    provider = use_provider(FakeProvider())
    clients = [reader_client(org, f"reader{index}")[0] for index in range(4)]
    first = read_stream(ask(clients[0], org))
    assert first[-1][1]["status"] == "answered"
    spent = DailySpend.objects.get().settled_amount
    settings.GENERATION_DAILY_CAP_MICRO_USD = spent  # 이제 어떤 예약도 상한을 넘는다
    calls_before, rows_before = provider.calls, GenerationCall.objects.count()

    results = [read_stream(ask(client, org))[-1][1] for client in clients[1:]]

    assert [r["reason"] for r in results] == ["DAILY_SPEND_CAP_REACHED"] * 3
    assert provider.calls == calls_before == 1 and GenerationCall.objects.count() == rows_before == 1


def test_concurrent_requests_at_the_cap_send_at_most_what_fits(settings, org, corpus, use_provider):
    from answers.assemble import build_request, load_chunks
    from answers.spend import estimate_worst_case
    from search.scope import AccessScope

    settings.QUERY_PROCESSING_CONCURRENCY = 8
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    clients = [reader_client(org, f"reader{index}")[0] for index in range(5)]
    # 상한은 요청 한 건의 예약액 둘이 들어가는 크기다.
    user = make_user("sizer")
    make_membership(org, user, Role.MEMBER)
    request = build_request(QUESTION, [], load_chunks(AccessScope(org.id, user.id), [c.id for c in corpus[3]]))
    settings.GENERATION_DAILY_CAP_MICRO_USD = estimate_worst_case(request, settings.GENERATION_MAX_TOKENS) * 2 + 10

    responses = [ask(client, org) for client in clients]
    wait_until(lambda: provider.calls >= 2)
    time.sleep(0.5)  # 나머지 세 건이 상한에 막혀 근거 전용으로 끝날 시간
    in_flight = provider.calls
    gate.set()
    results = [read_stream(response)[-1][1] for response in responses]

    assert in_flight == 2 and provider.calls == 2
    assert sorted(r["status"] for r in results) == ["answered", "answered", "evidence_only", "evidence_only", "evidence_only"]
    assert {r["reason"] for r in results if r["status"] == "evidence_only"} == {"DAILY_SPEND_CAP_REACHED"}
    assert GenerationCall.objects.count() == 2


# 연결 수

def count_connections():
    connections.close_all()
    with connections["default"].cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")
        return cursor.fetchone()[0]


def test_the_database_connection_count_is_unchanged_after_many_queries(org, corpus, use_provider):
    use_provider(FakeProvider())
    client, _ = reader_client(org, "reader")
    read_stream(ask(client, org))  # 한 번 돌려 한 번만 생기는 연결을 정리한다
    before = count_connections()

    for _ in range(6):
        assert read_stream(ask(client, org))[-1][0] == "result"
    assert wait_until(lambda: count_connections() == before, 5)

    assert count_connections() == before


def test_the_processing_thread_holds_no_database_connection_while_it_calls_the_provider(org, corpus, use_provider):
    seen = {}

    class Probing(FakeProvider):
        def generate(self, request):
            seen["connection_open"] = connections["default"].connection is not None
            return super().generate(request)

    use_provider(Probing())
    client, _ = reader_client(org, "reader")

    read_stream(ask(client, org))

    assert seen == {"connection_open": False}


# 폴더 범위 질문의 응답 바이트

UUID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
TIME_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.]+Z")


def stream_bytes(response):
    raw = b"".join(response.streaming_content).decode()
    return TIME_PATTERN.sub("<time>", UUID_PATTERN.sub("<uuid>", raw))


def test_missing_hidden_other_org_and_empty_folders_give_byte_identical_responses(org):
    from tests.factories import make_department

    department = make_department(org)
    hidden = make_folder(org)
    make_indexed_document(org, hidden, texts=[f"{QUESTION} 숨은 부서 문서"], visibility="DEPARTMENTS", departments=(department,))
    empty = make_folder(org)
    make_indexed_document(org, texts=["다른 폴더의 보이는 문서"])
    other_org_folder = make_folder(make_org("다른조직"))
    client, _ = reader_client(org, "reader")

    responses = {}
    for label, folder_id in {"missing": uuid.uuid4(), "hidden": hidden.id, "other_org": other_org_folder.id, "empty": empty.id}.items():
        response = ask(client, org, scope_folder_id=str(folder_id))
        responses[label] = (response.status_code, response["Content-Type"], response["Cache-Control"], stream_bytes(response))

    assert len(set(responses.values())) == 1
    status, content_type, _, raw = responses["missing"]
    assert status == 200 and content_type.startswith("text/event-stream")
    assert '"status": "withheld"' in raw and "NO_ALLOWED_EVIDENCE" in raw


def test_a_malformed_scope_folder_id_is_400_unlike_the_three_hidden_cases(org, corpus):
    client, _ = reader_client(org, "reader")

    assert_problem(ask(client, org, scope_folder_id="123"), 400, "INVALID_INPUT")


# 시연 계정

@pytest.fixture
def demo(org, settings):
    settings.DEMO_LOGIN_ENABLED = True
    user = make_user("demo-purchasing")
    user.set_unusable_password()
    user.save()
    make_membership(org, user, Role.DEMO)

    def visit_client():
        client = new_client()
        assert post(client, "/api/v1/auth/demo-login/", {"account": "demo-purchasing"}, csrf_token(client)).status_code == 200
        return client

    return user, visit_client


def test_a_demo_query_is_stored_under_its_visit_and_counted_against_the_session_limit(org, corpus, demo, use_provider):
    use_provider(FakeProvider())
    user, visit_client = demo
    client = visit_client()

    events = read_stream(ask(client, org))

    visit = DemoVisit.objects.get()
    conversation = Conversation.unscoped.get(pk=events[0][1]["conversation_id"])
    assert conversation.demo_visit_id == visit.id
    call = GenerationCall.objects.get()
    assert call.session_ref and str(visit.id) not in call.session_ref
    visit.refresh_from_db()
    assert visit.last_active_at > visit.created_at


def test_another_visit_cannot_continue_a_demo_conversation_and_the_other_visits_run_in_parallel(org, corpus, demo, use_provider):
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    user, visit_client = demo
    first, second = visit_client(), visit_client()
    running = ask(first, org)
    assert provider.entered.wait(5)
    conversation_id = Turn.objects.get().conversation_id

    # 같은 계정의 다른 방문 세션: 그 대화는 404이고(Outside #3), 새 질문은 막히지 않는다(D8). 같은 IP라서 시연 IP당 1건은 걸린다.
    assert_problem(ask(second, org, conversation_id=str(conversation_id)), 404, "NOT_FOUND")
    blocked = ask(second, org)
    gate.set()
    read_stream(running)

    data = assert_problem(blocked, 429, "RATE_LIMITED")
    assert data["reason"] == "APP_RATE_LIMITED"


def test_the_same_demo_visit_twice_is_generation_in_progress_even_from_the_same_ip(org, corpus, demo, use_provider):
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    _, visit_client = demo
    client = visit_client()
    running = ask(client, org)
    assert provider.entered.wait(5)

    second = ask(client, org)

    assert assert_problem(second, 429, "RATE_LIMITED")["reason"] == "GENERATION_IN_PROGRESS"
    gate.set()
    read_stream(running)


def test_a_demo_user_without_a_visit_is_401(org, corpus):
    client, _ = reader_client(org, "demo-no-visit", Role.DEMO)

    assert_problem(ask(client, org), 401, "AUTH_REQUIRED")


# 시드 질문

def test_the_seed_questions_list_the_organizations_questions_in_order(org):
    SeedQuestion.objects.create(org=org, text="둘째 질문", position=1)
    SeedQuestion.objects.create(org=org, text="첫 질문", position=0)
    SeedQuestion.objects.create(org=make_org("다른조직"), text="남의 질문", position=0)
    client, _ = reader_client(org, "reader")

    response = client.get(api_url(org, "seed-questions/"))

    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    results = body(response)["results"]
    assert [item["text"] for item in results] == ["첫 질문", "둘째 질문"]
    assert all(set(item) == {"id", "text"} for item in results)


def test_a_seed_question_id_asks_that_question(org, corpus, use_provider):
    provider = use_provider(FakeProvider())
    seed = SeedQuestion.objects.create(org=org, text=QUESTION, position=0)
    client, _ = reader_client(org, "reader")

    events = read_stream(post(client, queries_url(org), {"seed_question_id": str(seed.id)}, csrf_token(client)))

    assert events[-1][0] == "result" and provider.requests[0].question == QUESTION
    assert Turn.objects.get().question == QUESTION


def test_an_unknown_or_foreign_seed_question_is_404(org, corpus):
    foreign = SeedQuestion.objects.create(org=make_org("다른조직"), text="남의 시드", position=0)
    client, _ = reader_client(org, "reader")

    for seed_id in (uuid.uuid4(), foreign.id):
        assert_problem(post(client, queries_url(org), {"seed_question_id": str(seed_id)}, csrf_token(client)), 404, "NOT_FOUND")


# 429 순서(D23): 자기 진행 중 행이 먼저, 프로세스 자리 같은 앱 한도는 그다음이다

def test_a_user_with_a_running_query_gets_generation_in_progress_even_when_every_slot_is_taken(settings, org, corpus, use_provider):
    settings.QUERY_PROCESSING_CONCURRENCY = 1
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    client, _ = reader_client(org, "reader")
    first = ask(client, org)
    assert provider.entered.wait(5)  # 자리 1개를 이 사용자의 질의가 쥐고 있다

    second = ask(client, org)

    assert assert_problem(second, 429, "RATE_LIMITED")["reason"] == "GENERATION_IN_PROGRESS"
    gate.set()
    read_stream(first)


def test_a_refused_start_does_not_leak_or_double_release_a_slot(settings, org, corpus, use_provider):
    from answers import stream

    settings.QUERY_PROCESSING_CONCURRENCY = 2
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    client, _ = reader_client(org, "reader")
    first = ask(client, org)
    assert provider.entered.wait(5)
    assert stream._slots_used == 1

    assert ask(client, org).status_code == 429  # 자기 진행 중 행 때문에 거절: 자리를 얻지도 돌려주지도 않는다

    assert stream._slots_used == 1
    gate.set()
    read_stream(first)
    assert wait_until(lambda: stream._slots_used == 0)


# 스트림 전 단계가 커밋된 뒤 실패하면 표시와 턴을 되돌린다

class BoomThread:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        raise RuntimeError("스레드를 시작하지 못했다")


def test_when_the_thread_cannot_start_the_row_is_removed_the_turn_fails_and_the_slot_is_returned_once(monkeypatch, settings, org, corpus, use_provider):
    from answers import stream

    settings.QUERY_PROCESSING_CONCURRENCY = 2
    gate = threading.Event()
    provider = use_provider(FakeProvider(gate=gate))
    holder, _ = reader_client(org, "holder")
    victim, victim_user = reader_client(org, "victim")
    running = ask(holder, org)
    assert provider.entered.wait(5)
    assert stream._slots_used == 1  # 다른 사용자의 질의가 자리 1개를 쥐고 있다

    monkeypatch.setattr(stream.threading, "Thread", BoomThread)
    victim.raise_request_exception = False
    failed = post(victim, queries_url(org), {"question": QUESTION}, csrf_token(victim))
    monkeypatch.undo()

    assert failed.status_code == 500
    assert stream._slots_used == 1  # 이중 반납이면 0이 된다
    assert not InProgressQuery.objects.filter(user=victim_user).exists()
    turn = Turn.objects.get(conversation_id__in=Conversation.unscoped.filter(user=victim_user).values("id"))
    assert (turn.status, turn.reason, turn.question) == ("failed", "INTERNAL_ERROR", QUESTION)
    gate.set()
    read_stream(running)
    # 막히지 않고 바로 다시 질문할 수 있다.
    assert read_stream(ask(victim, org))[-1][0] == "result"
