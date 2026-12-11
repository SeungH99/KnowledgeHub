"""append_turn(ERD 2.5, 아키텍처 2절): 턴 쓰기의 한 곳. 첫 질문이면 대화를 만들고, 대화가 이미 지워졌으면 턴만 건너뛴다(D10)."""

import uuid

import pytest

from conversations import citations
from conversations.models import Conversation, Turn, TurnScope
from conversations.services import TurnResult, append_turn
from conversations.subject import Subject
from library.formats import locator as locators
from organizations.models import Role, User
from tests.answers_helpers import make_query_record
from tests.conversation_helpers import make_conversation, make_member, make_visit
from tests.factories import make_org
from tests.search_helpers import make_indexed_document

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def user(org):
    return make_member(org)[0]


@pytest.fixture
def subject(org, user):
    return Subject(org.id, user.id, None)


def answered(**changes):
    fields = {
        "question": "발주 승인은 누가 하나요?",
        "result_status": "answered",
        "reason": "GENERATED",
        "answer_blocks": [{"text": "구매팀장이 승인합니다.", "citation_ids": ["c1"]}],
    }
    fields.update(changes)
    return TurnResult(**fields)


def test_the_first_question_creates_the_conversation_for_the_subject_with_a_title(org, user, subject):
    turn = append_turn(subject, None, answered())

    conversation = Conversation.unscoped.get(pk=turn.conversation_id)
    assert (conversation.org_id, conversation.user_id, conversation.demo_visit_id) == (org.id, user.id, None)
    assert conversation.title == "발주 승인은 누가 하나요?"
    assert (turn.position, turn.status, turn.org_id) == (0, "done", org.id)


def test_a_demo_subject_creates_a_conversation_bound_to_its_visit(org):
    user, _ = make_member(org, Role.DEMO)
    visit = make_visit(org, user)

    turn = append_turn(Subject(org.id, user.id, visit.id), None, answered())

    assert Conversation.unscoped.get(pk=turn.conversation_id).demo_visit_id == visit.id


def test_the_title_is_the_front_of_the_first_question_with_whitespace_collapsed(subject):
    long_question = "구매  승인\n절차를   " + "아주 긴 질문 " * 30

    turn = append_turn(subject, None, answered(question=long_question))

    title = Conversation.unscoped.get(pk=turn.conversation_id).title
    assert title.startswith("구매 승인 절차를 아주 긴 질문")
    assert len(title) <= 40 and "\n" not in title and "  " not in title


def test_a_follow_up_turn_gets_the_next_position_and_moves_the_conversation_up(org, user, subject):
    first = append_turn(subject, None, answered())
    conversation = Conversation.unscoped.get(pk=first.conversation_id)
    before = conversation.updated_at

    second = append_turn(subject, conversation, answered(question="그 승인은 누가 하나요?"))

    assert (second.conversation_id, second.position) == (conversation.id, 1)
    assert Conversation.unscoped.get(pk=conversation.pk).updated_at > before
    assert Conversation.unscoped.get(pk=conversation.pk).title == "발주 승인은 누가 하나요?"


def test_the_answer_citations_and_used_chunks_are_stored_as_given(org, subject):
    _, _, _, chunks = make_indexed_document(org, texts=["근거 하나", "근거 둘"])
    snapshots = [citations.build_snapshot(chunks[1], "c1"), citations.build_snapshot(chunks[0], "c2")]
    # 질의 기록이 생긴 뒤(이슈 9)에는 query_record_id가 실제 질의 기록을 가리켜야 한다(복합 FK).
    query_record_id = make_query_record(org, User.objects.get(pk=subject.user_id)).id

    turn = append_turn(
        subject,
        None,
        answered(
            cited_chunk_ids=[chunks[1].id, chunks[0].id],
            citation_snapshots=snapshots,
            used_chunk_ids=[chunks[0].id, chunks[1].id],
            query_record_id=query_record_id,
        ),
    )

    stored = Turn.objects.get(pk=turn.pk)
    assert stored.cited_chunk_ids == [chunks[1].id, chunks[0].id]
    assert stored.used_chunk_ids == [chunks[0].id, chunks[1].id]
    assert stored.citation_snapshots == snapshots
    assert stored.answer_blocks == [{"text": "구매팀장이 승인합니다.", "citation_ids": ["c1"]}]
    assert (stored.result_status, stored.reason, stored.query_record_id) == ("answered", "GENERATED", query_record_id)


def test_an_evidence_only_turn_keeps_its_evidence_snapshots_without_citations(org, subject):
    _, _, _, chunks = make_indexed_document(org, texts=["근거"])
    evidence = citations.build_snapshot(chunks[0], "c1", kind="evidence")

    turn = append_turn(
        subject,
        None,
        TurnResult(
            question="질문",
            result_status="evidence_only",
            reason="DAILY_SPEND_CAP_REACHED",
            message="오늘 생성 한도에 닿았습니다.",
            citation_snapshots=[evidence],
            used_chunk_ids=[chunks[0].id],
        ),
    )

    stored = Turn.objects.get(pk=turn.pk)
    assert stored.cited_chunk_ids == [] and stored.citation_snapshots == [evidence]
    assert stored.message == "오늘 생성 한도에 닿았습니다."


def test_a_folder_scoped_question_stores_only_the_folder_id(org, subject):
    folder_id = uuid.uuid4()

    scoped = append_turn(subject, None, answered(scope_folder_id=folder_id))
    plain = append_turn(subject, Conversation.unscoped.get(pk=scoped.conversation_id), answered())

    assert TurnScope.objects.get(turn=scoped).folder_id == folder_id
    assert not TurnScope.objects.filter(turn=plain).exists()


@pytest.mark.parametrize("status", ["pending", "failed"])
def test_a_pending_or_failed_turn_keeps_the_question_without_an_answer(subject, status):
    turn = append_turn(subject, None, TurnResult(question="질문", status=status))

    stored = Turn.objects.get(pk=turn.pk)
    assert (stored.status, stored.result_status, stored.answer_blocks) == (status, None, None)


def test_a_done_turn_needs_a_result_status_and_a_known_status(subject):
    with pytest.raises(ValueError):
        append_turn(subject, None, TurnResult(question="질문", status="done"))
    with pytest.raises(ValueError):
        append_turn(subject, None, TurnResult(question="질문", status="queued"))
    with pytest.raises(ValueError):
        append_turn(subject, None, TurnResult(question="  ", status="pending"))


def test_a_bad_snapshot_or_mismatched_citations_write_nothing_not_even_the_conversation(org, subject):
    _, _, _, chunks = make_indexed_document(org, texts=["근거"])
    good = citations.build_snapshot(chunks[0], "c1")
    bad_locator = {**good, "locator": {"kind": "page", "page": 0, "para": 1}}

    with pytest.raises(locators.InvalidLocator):
        append_turn(subject, None, answered(cited_chunk_ids=[chunks[0].id], citation_snapshots=[bad_locator]))
    with pytest.raises(ValueError):
        append_turn(subject, None, answered(cited_chunk_ids=[uuid.uuid4()], citation_snapshots=[good]))

    assert Conversation.unscoped.count() == 0 and Turn.objects.count() == 0


def test_a_deleted_conversation_skips_the_turn(org, user, subject):
    conversation = make_conversation(org, user)
    Conversation.unscoped.filter(pk=conversation.pk).delete()

    assert append_turn(subject, conversation, answered()) is None
    assert Turn.objects.count() == 0 and Conversation.unscoped.count() == 0


def test_another_subjects_conversation_is_never_written_to(org, user):
    other, _ = make_member(org)
    theirs = make_conversation(org, other)

    assert append_turn(Subject(org.id, user.id, None), theirs, answered()) is None
    assert Turn.objects.count() == 0


def test_an_evidence_snapshot_with_a_malformed_chunk_id_is_rejected_so_the_conversation_stays_openable(org, subject):
    _, _, _, chunks = make_indexed_document(org, texts=["근거"])
    evidence = citations.build_snapshot(chunks[0], "c1", kind="evidence")

    with pytest.raises(ValueError):
        append_turn(
            subject,
            None,
            TurnResult(question="질문", result_status="evidence_only", citation_snapshots=[{**evidence, "chunk_id": "abc"}]),
        )

    assert Conversation.unscoped.count() == 0 and Turn.objects.count() == 0
