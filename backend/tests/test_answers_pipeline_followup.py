"""질의 처리: 후속 질문(서버 조립 이전 턴, D2), 응답 커밋 재판정(`sent[]`, 3.4·4.3), 폴더 범위 질문의 구별 안 되는 응답(T11)."""

import json
import uuid

import pytest
from django.utils import timezone

from answers.models import GenerationCall, QueryRecord
from answers.providers.fake import FakeProvider
from conversations.models import Conversation, Turn
from conversations.reopen import open_conversation
from library.documents.models import Document
from organizations.models import Role
from search.scope import AccessScope
from tests.conversation_helpers import make_conversation, make_member, make_turn
from tests.factories import make_folder, make_org
from tests.query_helpers import make_subject, result_of, run_query, stored_turn
from tests.search_helpers import make_indexed_document

pytestmark = pytest.mark.django_db

QUESTION = "발주 승인은 누가 하나요?"
APPROVAL = "발주 승인은 구매팀장이 한다."
FOLLOW_UP = "그 승인은 언제까지 받나요?"


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def subject(org):
    return make_subject(org)


def soft_delete(document):
    Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())


def done_turn(conversation, question, cited=(), *, position=None, status="done"):
    return make_turn(conversation, position=position, question=question, status=status, cited_chunk_ids=list(cited))


def conversation_of(subject):
    from organizations.models import Organization, User

    return make_conversation(Organization.objects.get(pk=subject.org_id), User.objects.get(pk=subject.user_id))


def spy_candidates(monkeypatch):
    from search.api import candidates

    queries = []

    def spy(scope, query, **options):
        queries.append(query)
        return candidates(scope, query, **options)

    monkeypatch.setattr("answers.service.candidates", spy)
    return queries


def source_ids(request):
    return [result.source.removeprefix("kh:chunk:") for result in request.results]


# 후속 질문

def test_the_previous_question_is_sent_as_context_and_joined_into_the_search_query(monkeypatch, org, subject):
    make_indexed_document(org, texts=[APPROVAL, "승인 기한은 삼 일이다."])
    conversation = conversation_of(subject)
    done_turn(conversation, QUESTION)
    queries = spy_candidates(monkeypatch)
    provider = FakeProvider()

    run_query(subject, FOLLOW_UP, provider, conversation=conversation)

    assert provider.requests[0].prior_questions == [QUESTION]
    assert provider.requests[0].question == FOLLOW_UP
    assert queries == [f"{FOLLOW_UP} {QUESTION}"]


def test_a_first_question_searches_with_the_question_alone(monkeypatch, org, subject):
    make_indexed_document(org, texts=[APPROVAL])
    queries = spy_candidates(monkeypatch)

    run_query(subject, QUESTION, FakeProvider())

    assert queries == [QUESTION]


def test_only_the_last_t_done_turns_are_context_and_pending_and_failed_turns_are_skipped(settings, org, subject):
    settings.QUERY_PRIOR_TURNS = 2
    make_indexed_document(org, texts=[APPROVAL])
    conversation = conversation_of(subject)
    for index in range(4):
        done_turn(conversation, f"옛 질문 {index}")
    done_turn(conversation, "실패한 질문", status="failed")
    provider = FakeProvider()

    run_query(subject, FOLLOW_UP, provider, conversation=conversation)

    assert provider.requests[0].prior_questions == ["옛 질문 2", "옛 질문 3"]


def test_cited_chunks_of_earlier_turns_come_first_then_new_candidates_without_duplicates(org, subject):
    _, _, _, chunks = make_indexed_document(org, texts=[APPROVAL, "승인 기한은 삼 일이다.", "휴가는 팀장에게 신청한다."])
    conversation = conversation_of(subject)
    done_turn(conversation, QUESTION, [chunks[2].id, chunks[0].id])
    provider = FakeProvider()

    run_query(subject, FOLLOW_UP, provider, conversation=conversation)

    ids = source_ids(provider.requests[0])
    assert ids[:2] == [str(chunks[2].id), str(chunks[0].id)]  # 인용 순서 그대로
    assert ids[2:] == [str(chunks[1].id)]  # 이미 보낸 청크는 새 후보에서 빠진다
    assert len(ids) == len(set(ids))
    sent_in_turn = [str(chunk_id) for chunk_id in stored_turn_for(subject).used_chunk_ids]
    assert sent_in_turn == ids


def stored_turn_for(subject):
    return Turn.objects.filter(org_id=subject.org_id).order_by("-position", "-created_at").first()


def test_prior_chunks_are_capped_at_p_keeping_the_newest_in_original_order(settings, org, subject):
    settings.QUERY_PRIOR_CHUNKS = 2
    _, _, _, chunks = make_indexed_document(org, texts=["가 문단", "나 문단", "다 문단"])
    conversation = conversation_of(subject)
    done_turn(conversation, "첫 질문", [chunks[0].id])
    done_turn(conversation, "둘째 질문", [chunks[1].id, chunks[2].id])
    provider = FakeProvider()

    run_query(subject, FOLLOW_UP, provider, conversation=conversation)

    assert source_ids(provider.requests[0])[:2] == [str(chunks[1].id), str(chunks[2].id)]


def test_the_new_candidates_are_capped_at_n(settings, org, subject):
    settings.QUERY_NEW_CANDIDATES = 2
    make_indexed_document(org, texts=[f"구매 승인 문단 {index}" for index in range(5)])
    provider = FakeProvider()

    run_query(subject, QUESTION, provider)

    assert len(provider.requests[0].results) == 2


def test_a_follow_up_with_only_prior_chunks_still_generates_when_the_search_finds_nothing_new(monkeypatch, org, subject):
    _, _, _, chunks = make_indexed_document(org, texts=[APPROVAL])
    conversation = conversation_of(subject)
    done_turn(conversation, QUESTION, [chunks[0].id])
    from search.hybrid import SearchResult

    monkeypatch.setattr("answers.service.candidates", lambda scope, query: SearchResult([], 0, None))
    provider = FakeProvider()

    _, events = run_query(subject, FOLLOW_UP, provider, conversation=conversation)

    assert provider.calls == 1 and result_of(events)[1]["status"] == "answered"


def test_a_conversation_of_someone_else_is_not_found_before_any_row_is_written(org, subject):
    from rest_framework.exceptions import NotFound

    other, _ = make_member(org)
    theirs = make_conversation(org, other)

    with pytest.raises(NotFound):
        run_query(subject, FOLLOW_UP, FakeProvider(), conversation=theirs)

    assert Turn.objects.count() == 0


# 저장 턴 안의 철회된 청크는 없었던 경우와 같다(응답 동일성, N1)

def normalized_request(request):
    return ([(r.title, r.paragraphs) for r in request.results], request.prior_questions, request.question, request.system)


def normalized_result(data):
    body = {key: value for key, value in data.items() if key not in ("query_id", "decided_at")}
    for item in body["citations"] + body["evidence"]:
        for key in ("chunk_id", "file_url"):
            item.pop(key, None)
        item["document"].pop("id", None)
        item["version"].pop("id", None)
    return body


def test_a_revoked_chunk_of_a_stored_turn_leaves_the_request_and_the_response_as_if_it_never_existed(settings):
    # 질문과 겹치는 낱말 수가 문단마다 달라 검색 순위가 동률 없이 정해진다(동률이면 청크 ID 순이라 조직마다 순서가 달라진다).
    shared = ["승인은 구매팀장이 한다.", "언제까지 받나요? 승인은 삼 일 안에 받는다.", "휴가는 팀장에게 신청한다."]
    # 장면 A: 이전 턴이 인용한 청크 X가 있었다가 철회됐다.
    org_a = make_org("조직A")
    subject_a = make_subject(org_a)
    doc_x, _, _, chunk_x = make_indexed_document(org_a, texts=["철회될 비밀 문단입니다 카나리아-X."])
    make_indexed_document(org_a, title="공용 규정", texts=shared)
    conversation_a = conversation_of(subject_a)
    done_turn(conversation_a, QUESTION, [chunk_x[0].id])
    soft_delete(doc_x)
    # 장면 B: 같은 코퍼스에 X가 처음부터 없었고 이전 턴은 인용이 없다.
    org_b = make_org("조직B")
    subject_b = make_subject(org_b)
    make_indexed_document(org_b, title="공용 규정", texts=shared)
    conversation_b = conversation_of(subject_b)
    done_turn(conversation_b, QUESTION, [])
    provider_a, provider_b = FakeProvider(), FakeProvider()

    job_a, events_a = run_query(subject_a, FOLLOW_UP, provider_a, conversation=conversation_a)
    job_b, events_b = run_query(subject_b, FOLLOW_UP, provider_b, conversation=conversation_b)

    assert normalized_request(provider_a.requests[0]) == normalized_request(provider_b.requests[0])
    _, result_a = result_of(events_a)
    _, result_b = result_of(events_b)
    assert normalized_result(result_a) == normalized_result(result_b)
    assert result_a["reason"] != "PERMISSION_CHANGED"
    # (1)~(3) 철회 ID, 문서명, canary가 모델 입력과 응답 어디에도 없다. (6) 질의 기록에도 없다.
    dumped = json.dumps([provider_a.requests[0].__dict__, result_a], default=str, ensure_ascii=False)
    for secret in (str(chunk_x[0].id), doc_x.title, "카나리아-X"):
        assert secret not in dumped
    record = QueryRecord.objects.get(pk=stored_turn(job_a).query_record_id)
    assert chunk_x[0].id not in record.used_chunk_ids and chunk_x[0].id not in stored_turn(job_a).used_chunk_ids


# 응답 커밋 재판정

class Revoking(FakeProvider):
    """호출 도중 문서를 철회하는 가짜 공급자(생성 중 권한 변경을 같은 스레드에서 결정적으로 만든다)."""

    def __init__(self, revoke, **kwargs):
        super().__init__(**kwargs)
        self.revoke = revoke

    def generate(self, request):
        self.revoke()
        return super().generate(request)


def test_a_sent_chunk_revoked_during_generation_discards_the_answer_and_keeps_only_allowed_evidence(org, subject):
    doc_ok, _, _, chunk_ok = make_indexed_document(org, texts=["승인 기한은 삼 일이다."])
    doc_gone, _, _, chunk_gone = make_indexed_document(org, texts=["발주 승인은 구매팀장이 한다 카나리아-G."])
    provider = Revoking(lambda: soft_delete(doc_gone))

    job, events = run_query(subject, QUESTION, provider)

    _, result = result_of(events)
    assert (result["status"], result["reason"]) == ("evidence_only", "PERMISSION_CHANGED")
    assert result["answer"] is None and result["citations"] == []
    assert [item["chunk_id"] for item in result["evidence"]] == [str(chunk_ok[0].id)]
    dumped = json.dumps(result, ensure_ascii=False)
    assert "카나리아-G" not in dumped and doc_gone.title not in dumped and str(chunk_gone[0].id) not in dumped
    record = QueryRecord.objects.get(pk=stored_turn(job).query_record_id)
    assert record.status == "EVIDENCE_ONLY" and record.used_chunk_ids == [chunk_ok[0].id]
    assert stored_turn(job).used_chunk_ids == [chunk_ok[0].id] and stored_turn(job).answer_blocks is None
    assert GenerationCall.objects.get().outcome == "DISCARDED_PERMISSION_CHANGED"


def test_when_every_sent_chunk_is_revoked_the_result_is_the_neutral_withheld_not_permission_changed(org, subject):
    document, _, _, _ = make_indexed_document(org, texts=[APPROVAL])
    provider = Revoking(lambda: soft_delete(document))

    job, events = run_query(subject, QUESTION, provider)

    _, result = result_of(events)
    assert (result["status"], result["reason"]) == ("withheld", "NO_ALLOWED_EVIDENCE")
    assert result["evidence"] == [] and result["citations"] == [] and document.title not in json.dumps(result, ensure_ascii=False)
    record = QueryRecord.objects.get(pk=stored_turn(job).query_record_id)
    assert (record.status, record.used_chunk_ids) == ("WITHHELD", [])


def test_the_revoked_document_loses_the_discarded_answer_from_a_reopened_conversation_too(org, subject):
    document, _, _, _ = make_indexed_document(org, texts=[APPROVAL])
    provider = Revoking(lambda: soft_delete(document))

    job, _ = run_query(subject, QUESTION, provider)

    body = open_conversation(subject, job.conversation_id)
    assert body["turns"][0]["result"]["status"] == "withheld"


def test_revoking_a_document_that_was_not_sent_does_not_discard_the_answer(settings, org, subject):
    settings.QUERY_NEW_CANDIDATES = 1  # 후보 하나만 보낸다. 나머지 문서는 보내지 않은 청크다
    _, _, _, sent_chunk = make_indexed_document(org, texts=[APPROVAL])
    unrelated, _, _, _ = make_indexed_document(org, texts=["무관한 문서"])
    provider = Revoking(lambda: soft_delete(unrelated))

    job, events = run_query(subject, QUESTION, provider)

    _, result = result_of(events)
    assert result["status"] == "answered" and result["reason"] == "GENERATED"  # 무관한 문서의 변경은 답을 버리지 않는다(OPEN-16)
    assert [r.source for r in provider.requests[0].results] == [f"kh:chunk:{sent_chunk[0].id}"]


def test_a_revoked_evidence_chunk_is_left_out_of_an_evidence_only_result_without_a_call(monkeypatch, settings, org, subject):
    from answers.service import load_chunks

    settings.GENERATION_ENABLED = False
    doc_gone, _, _, chunk_gone = make_indexed_document(org, texts=["발주 승인은 구매팀장이 한다 카나리아-H."])
    _, _, _, chunk_ok = make_indexed_document(org, texts=["승인 기한은 삼 일이다."])

    def load_then_revoke(scope, ids):
        loaded = load_chunks(scope, ids)
        soft_delete(doc_gone)  # 근거 목록을 읽은 직후, 응답 커밋 전에 철회된다
        return loaded

    monkeypatch.setattr("answers.service.load_chunks", load_then_revoke)

    job, events = run_query(subject, QUESTION, FakeProvider())

    _, result = result_of(events)
    assert result["status"] == "evidence_only" and result["reason"] == "GENERATION_DISABLED"
    assert [item["chunk_id"] for item in result["evidence"]] == [str(chunk_ok[0].id)]
    assert "카나리아-H" not in json.dumps(result, ensure_ascii=False)


def test_the_result_event_has_the_shape_of_the_reopened_result_plus_path_and_decision_time(org, subject):
    make_indexed_document(org, texts=[APPROVAL])

    job, events = run_query(subject, QUESTION, FakeProvider())

    _, result = result_of(events)
    reopened = open_conversation(subject, job.conversation_id)["turns"][0]["result"]
    assert {key: value for key, value in result.items() if key not in ("retrieval_path", "decided_at")} == reopened


# 폴더 범위 질문(T11): 없는·숨은·다른 조직·빈 폴더는 구별되지 않는다

def normalized_events(events):
    out = []
    for name, data in events:
        data = dict(data)
        data.pop("query_id", None)
        data.pop("decided_at", None)
        out.append((name, data))
    return json.dumps(out, sort_keys=True, ensure_ascii=False)


def test_missing_hidden_other_org_and_empty_folders_give_the_same_withheld_events(org):
    admin_only = make_org("다른조직")
    outsider_folder = make_folder(admin_only)
    # 이 사용자는 부서 문서를 못 보는 일반 멤버다. 숨은 폴더에는 그 부서 문서만 있다.
    from tests.factories import make_department

    secret_department = make_department(org)
    hidden_folder = make_folder(org)
    make_indexed_document(org, hidden_folder, texts=[f"{QUESTION} 숨은 부서 문서"], visibility="DEPARTMENTS", departments=(secret_department,))
    empty_folder = make_folder(org)
    make_indexed_document(org, texts=["다른 폴더의 보이는 문서"])
    reader = make_subject(org)
    runs, first_events = {}, None
    for label, folder_id in {
        "missing": uuid.uuid4(),
        "hidden": hidden_folder.id,
        "other_org": outsider_folder.id,
        "empty": empty_folder.id,
    }.items():
        provider = FakeProvider()
        _, events = run_query(reader, QUESTION, provider, scope_folder_id=folder_id)
        assert provider.calls == 0
        runs[label] = normalized_events(events)
        first_events = first_events or events

    assert len(set(runs.values())) == 1
    _, result = result_of(first_events)
    assert (result["status"], result["reason"]) == ("withheld", "NO_ALLOWED_EVIDENCE")


def test_the_scope_is_a_condition_added_to_permission_not_a_replacement(org):
    from tests.factories import make_department

    department = make_department(org)
    folder = make_folder(org)
    make_indexed_document(org, folder, texts=[f"{QUESTION} 부서 전용"], visibility="DEPARTMENTS", departments=(department,))
    reader = make_subject(org)

    provider = FakeProvider()
    _, events = run_query(reader, QUESTION, provider, scope_folder_id=folder.id)

    assert result_of(events)[1]["status"] == "withheld" and provider.calls == 0


def test_a_scoped_conversation_reopens_with_the_folder_name_only_when_the_folder_is_visible(org):
    visible = make_folder(org, name="구매 규정")
    make_indexed_document(org, visible, texts=[APPROVAL])
    reader = make_subject(org)

    job, _ = run_query(reader, QUESTION, FakeProvider(), scope_folder_id=visible.id)
    other_job, _ = run_query(reader, QUESTION, FakeProvider(), scope_folder_id=uuid.uuid4())

    assert open_conversation(reader, job.conversation_id)["turns"][0]["scope"] == {"folder_id": str(visible.id), "name": "구매 규정"}
    assert open_conversation(reader, other_job.conversation_id)["turns"][0]["scope"] == {"folder_id": None, "name": None}
