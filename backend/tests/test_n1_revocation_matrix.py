"""N1 정리(이슈 18, KH01, 기능정의서 KH-F08 단언 8개): 저장 턴 안의 철회된 청크와 남의 대화 ID. 가짜 공급자 캡처로 다음을 단언한다.

(1) 모델 입력 `source`에 철회 ID 없음 (2) 모델 입력 전체에 철회 문서의 canary·문서명 없음 (3) 응답 모든 필드에 철회 ID·문서명·canary 없음 (4) `reason`이 PERMISSION_CHANGED 아님
(5) 응답이 그 철회 ID가 없었던 경우와 같음 (6) 남의 대화 ID는 404이고 모델 입력에 그 대화의 질문 원문 없음 (7) `QueryRecord.used_chunk_ids`와 로그에 철회 ID·질문 원문 없음
(8) 다시 열 때 재판정 실패 답의 사본이 응답에 없음. 철회 방식 두 가지(문서 삭제, 부서 소속 제거)로 같은 단언을 돌린다. 생성 도중 철회 경합은 `test_answers_pipeline_followup.py`의 Revoking 공급자 시험이 맡는다.
"""

import json
import logging

import pytest
from django.utils import timezone
from rest_framework.exceptions import NotFound

from answers.models import QueryRecord
from answers.providers.fake import FakeProvider
from conversations import citations
from conversations.models import Turn
from conversations.reopen import open_conversation
from conversations.subject import Subject
from library.documents.models import Document
from organizations.models import DepartmentMembership, Role
from tests.conversation_helpers import make_conversation, make_member, make_turn, make_visit
from tests.factories import make_department, make_org
from tests.query_helpers import result_of, run_query, stored_turn
from tests.search_helpers import make_indexed_document

pytestmark = pytest.mark.django_db

CANARY = "카나리아-철회-4242"
HIDDEN_TITLE = "철회될 비공개 규정.md"
SHARED = ["승인은 구매팀장이 한다.", "언제까지 받나요? 승인은 삼 일 안에 받는다.", "휴가는 팀장에게 신청한다."]
FIRST = "발주 승인은 누가 하나요?"
FOLLOW_UP = "언제까지 받나요?"
KINDS = ["document_deleted", "department_removed"]


def build(kind, *, with_hidden=True):
    """부서 A 소속 사용자와 공용 문서, 부서 A 전용 문서 X(canary), 이전 턴이 X를 인용한 대화. kind 방식으로 철회까지 한다."""
    org = make_org(f"조직-{kind}-{with_hidden}")
    department = make_department(org, "구매팀")
    user, _ = make_member(org)
    DepartmentMembership.objects.create(org=org, department=department, user=user)
    subject = Subject(org.id, user.id, None)
    make_indexed_document(org, title="공용 규정.md", texts=SHARED)
    conversation = make_conversation(org, user)
    cited = []
    hidden = chunk = None
    if with_hidden:
        hidden, _, _, chunks = make_indexed_document(
            org, title=HIDDEN_TITLE, visibility="DEPARTMENTS", departments=[department], texts=[f"발주 승인 비밀 문단입니다 {CANARY}."]
        )
        chunk = chunks[0]
        cited = [chunk.id]
    make_turn(conversation, question=FIRST, cited_chunk_ids=cited, result_status="answered")
    if with_hidden:
        if kind == "document_deleted":
            Document.objects.filter(pk=hidden.pk).update(deleted_at=timezone.now())
        else:
            DepartmentMembership.objects.filter(org=org, department=department, user=user).delete()
    return subject, conversation, hidden, chunk


def secrets_of(hidden, chunk):
    return [str(chunk.id), HIDDEN_TITLE, CANARY, hidden.title]


def dump_request(provider):
    return json.dumps([r.__dict__ for r in provider.requests], default=lambda o: o.__dict__, ensure_ascii=False)


@pytest.mark.parametrize("kind", KINDS)
def test_assertions_1_and_2_the_model_input_has_no_revoked_source_title_or_canary(kind):
    subject, conversation, hidden, chunk = build(kind)
    provider = FakeProvider()

    run_query(subject, FOLLOW_UP, provider, conversation=conversation)

    assert provider.calls == 1
    assert all(chunk.id.hex not in r.source.replace("-", "") for r in provider.requests[0].results)
    dumped = dump_request(provider)
    for secret in secrets_of(hidden, chunk):
        assert secret not in dumped, secret


@pytest.mark.parametrize("kind", KINDS)
def test_assertions_3_and_4_no_field_of_the_response_has_the_revoked_data_and_the_reason_is_not_permission_changed(kind):
    subject, conversation, hidden, chunk = build(kind)

    _, events = run_query(subject, FOLLOW_UP, FakeProvider(), conversation=conversation)

    name, result = result_of(events)
    assert name == "result" and result["reason"] != "PERMISSION_CHANGED"
    dumped = json.dumps(events, ensure_ascii=False, default=str)
    for secret in secrets_of(hidden, chunk):
        assert secret not in dumped, secret


@pytest.mark.parametrize("kind", KINDS)
def test_assertion_5_the_response_equals_the_one_where_the_revoked_chunk_never_existed(kind):
    subject, conversation, hidden, chunk = build(kind)
    control_subject, control_conversation, _, _ = build(kind, with_hidden=False)
    provider, control = FakeProvider(), FakeProvider()

    _, events = run_query(subject, FOLLOW_UP, provider, conversation=conversation)
    _, control_events = run_query(control_subject, FOLLOW_UP, control, conversation=control_conversation)

    def shape(request):
        return ([(r.title, r.paragraphs) for r in request.results], request.prior_questions, request.question)

    def body(data):
        data = {k: v for k, v in data.items() if k not in ("query_id", "decided_at")}
        for item in data["citations"] + data["evidence"]:
            for key in ("chunk_id", "file_url"):
                item.pop(key, None)
            item["document"].pop("id", None)
            item["version"].pop("id", None)
        return data

    assert shape(provider.requests[0]) == shape(control.requests[0])
    assert body(result_of(events)[1]) == body(result_of(control_events)[1])


@pytest.mark.parametrize("kind", KINDS)
def test_assertion_7_the_query_record_the_turn_and_the_logs_hold_neither_the_revoked_id_nor_the_question_text(kind, caplog):
    subject, conversation, hidden, chunk = build(kind)
    caplog.set_level(logging.DEBUG)
    unique = "유일한후속질문표식 언제까지 받나요?"

    job, _ = run_query(subject, unique, FakeProvider(), conversation=conversation)

    record = QueryRecord.objects.get(pk=stored_turn(job).query_record_id)
    assert chunk.id not in record.used_chunk_ids and chunk.id not in stored_turn(job).used_chunk_ids
    assert str(chunk.id) not in caplog.text and CANARY not in caplog.text
    assert "유일한후속질문표식" not in caplog.text  # 질문 원문은 로그에 남기지 않는다(OPEN-10)


@pytest.mark.parametrize("kind", KINDS)
def test_assertion_8_a_reopened_conversation_does_not_return_the_answer_that_cited_the_revoked_chunk(kind):
    org = make_org(f"다시열기-{kind}")
    department = make_department(org, "구매팀")
    user, _ = make_member(org)
    DepartmentMembership.objects.create(org=org, department=department, user=user)
    hidden, _, _, chunks = make_indexed_document(org, title=HIDDEN_TITLE, visibility="DEPARTMENTS", departments=[department], texts=[f"발주 승인 비밀 문단입니다 {CANARY}."])
    conversation = make_conversation(org, user)
    snapshot = citations.build_snapshot(chunks[0], "c1")
    make_turn(
        conversation, question=FIRST, result_status="answered", answer_blocks=[{"text": f"승인은 비공개입니다 {CANARY}.", "citation_ids": ["c1"]}],
        cited_chunk_ids=[chunks[0].id], used_chunk_ids=[chunks[0].id], citation_snapshots=[snapshot],
    )
    if kind == "document_deleted":
        Document.objects.filter(pk=hidden.pk).update(deleted_at=timezone.now())
    else:
        DepartmentMembership.objects.filter(org=org, department=department, user=user).delete()

    body = open_conversation(Subject(org.id, user.id, None), conversation.id)

    dumped = json.dumps(body, ensure_ascii=False, default=str)
    for secret in (str(chunks[0].id), HIDDEN_TITLE, CANARY, "승인은 비공개입니다"):
        assert secret not in dumped, secret
    assert body["turns"][0]["hidden"] is True and body["turns"][0]["result"] is None  # 가린 답은 본문·인용·사본이 없다
    assert body["turns"][0]["question"] == FIRST  # 사용자 자신의 질문은 남는다


def other_conversation(kind):
    org = make_org(f"남의대화-{kind}")
    mine, _ = make_member(org)
    make_indexed_document(org, title="공용 규정.md", texts=SHARED)
    if kind == "other_user":
        theirs, _ = make_member(org)
        conversation = make_conversation(org, theirs)
        subject = Subject(org.id, mine.id, None)
    elif kind == "other_org":
        other = make_org("다른조직")
        theirs, _ = make_member(other)
        conversation = make_conversation(other, theirs)
        subject = Subject(org.id, mine.id, None)
    else:  # other_visit: 같은 체험 계정의 다른 방문 세션
        demo, _ = make_member(org, Role.DEMO)
        first, second = make_visit(org, demo), make_visit(org, demo)
        conversation = make_conversation(org, demo, first)
        subject = Subject(org.id, demo.id, second.id)
    make_turn(conversation, question="남의 대화에만 있는 질문 원문 표식", result_status="answered")
    return subject, conversation


@pytest.mark.parametrize("kind", ["other_user", "other_org", "other_visit"])
def test_assertion_6_someone_elses_conversation_id_is_not_found_and_nothing_reaches_the_model_or_the_logs(kind, caplog):
    subject, conversation = other_conversation(kind)
    provider = FakeProvider()
    caplog.set_level(logging.DEBUG)
    before = Turn.objects.count()

    with pytest.raises(NotFound):
        run_query(subject, FOLLOW_UP, provider, conversation=conversation)

    assert provider.calls == 0 and provider.requests == []
    assert Turn.objects.count() == before
    assert "남의 대화에만 있는 질문 원문 표식" not in caplog.text


@pytest.mark.parametrize("kind", KINDS)
def test_the_first_question_right_after_a_revocation_exposes_nothing_of_the_revoked_document(kind):
    subject, _, hidden, chunk = build(kind)
    provider = FakeProvider()

    _, events = run_query(subject, FIRST, provider)

    dumped = dump_request(provider) + json.dumps(events, ensure_ascii=False, default=str)
    for secret in secrets_of(hidden, chunk):
        assert secret not in dumped, secret
