"""다시 열 때 재판정과 질문별 범위 이름(아키텍처 3.4, API 명세서 4.1절, KH01 N1, 확장 D56, eng 2회차 D5).

재판정은 현재 열람 ACL + 활성 색인이다. 답마다 쓰인 청크(보낸 청크 ∪ 인용 ∪ 근거)가 하나라도 허용 밖이면 그 답 전체를 가린다.
호출은 대화 전체에서 `allowed_chunks` 1회, `visible_folders` 1회다(턴 수와 무관).
"""

import json
import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from conversations import citations, reopen
from conversations.reopen import open_conversation
from conversations.services import TurnResult, append_turn
from conversations.subject import Subject
from library.documents.models import Document
from library.folders.models import Folder
from organizations.models import Role
from tests.conversation_helpers import make_conversation, make_member
from tests.document_helpers import make_job
from tests.factories import make_department, make_folder, make_org
from tests.search_helpers import add_chunk, make_indexed_document

pytestmark = pytest.mark.django_db

CANARY = "비밀근거문장-하늘색고래"


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def user(org):
    return make_member(org)[0]


@pytest.fixture
def subject(org, user):
    return Subject(org.id, user.id, None)


def dump(body):
    return json.dumps(body, ensure_ascii=False)


def answer_turn(subject, conversation, chunks, *, question="발주 승인은 누가 하나요?", sent=(), folder_id=None):
    """chunks를 모두 인용한 답 한 건을 저장한다. sent는 인용하지 않았지만 모델에 보낸 청크다."""
    snapshots = [citations.build_snapshot(chunk, f"c{index}") for index, chunk in enumerate(chunks, 1)]
    return append_turn(
        subject,
        conversation,
        TurnResult(
            question=question,
            result_status="answered",
            reason="GENERATED",
            answer_blocks=[{"text": "구매팀장이 승인합니다.", "citation_ids": [s["id"] for s in snapshots]}],
            cited_chunk_ids=[chunk.id for chunk in chunks],
            citation_snapshots=snapshots,
            used_chunk_ids=[chunk.id for chunk in [*chunks, *sent]],
            scope_folder_id=folder_id,
        ),
    )


def conversation_of(turn):
    from conversations.models import Conversation

    return Conversation.unscoped.get(pk=turn.conversation_id)


def restrict(document):
    """문서를 아무 부서에도 열지 않는다(열람 ACL 밖)."""
    Document.objects.filter(pk=document.pk).update(visibility="DEPARTMENTS")


def reindex(document, version, texts):
    """같은 버전을 다시 색인해 활성 색인 작업과 청크 ID가 바뀐다(옛 청크는 활성이 아니다)."""
    job = make_job(version, status="READY")
    chunks = [add_chunk(document, version, job, text, ordinal=index) for index, text in enumerate(texts)]
    Document.objects.filter(pk=document.pk).update(active_index_job_id=job.id, target_index_job_id=job.id)
    return chunks


def turn_bodies(body):
    return {turn["position"]: turn for turn in body["turns"]}


def test_an_allowed_answer_is_returned_with_blocks_and_public_citations(org, subject):
    document, version, _, chunks = make_indexed_document(org, texts=[CANARY])
    turn = answer_turn(subject, None, chunks)

    body = open_conversation(subject, turn.conversation_id)

    assert body["id"] == str(turn.conversation_id)
    only = body["turns"][0]
    assert (only["position"], only["status"], only["question"], only["hidden"]) == (0, "done", "발주 승인은 누가 하나요?", False)
    assert only["scope"] is None
    result = only["result"]
    assert (result["status"], result["reason"]) == ("answered", "GENERATED")
    assert result["answer"] == {"blocks": [{"text": "구매팀장이 승인합니다.", "citation_ids": ["c1"]}]}
    assert result["citations"] == [citations.public_citation(turn.citation_snapshots[0], org.id)]
    assert result["evidence"] == []
    assert result["citations"][0]["paragraphs"] == [{"block_index": 0, "text": CANARY}]


def test_an_answer_whose_cited_chunk_lost_access_is_hidden_without_any_copy(org, subject):
    document, _, _, chunks = make_indexed_document(org, texts=[CANARY])
    turn = answer_turn(subject, None, chunks)
    restrict(document)

    body = open_conversation(subject, turn.conversation_id)

    hidden = body["turns"][0]
    assert (hidden["hidden"], hidden["result"], hidden["question"]) == (True, None, "발주 승인은 누가 하나요?")
    assert CANARY not in dump(body) and document.title not in dump(body)


def test_an_answer_whose_cited_chunk_left_the_active_index_is_hidden(org, subject):
    document, version, _, chunks = make_indexed_document(org, texts=[CANARY])
    turn = answer_turn(subject, None, chunks)
    reindex(document, version, ["같은 내용을 다시 색인한 본문"])

    body = open_conversation(subject, turn.conversation_id)

    assert body["turns"][0]["hidden"] is True and body["turns"][0]["result"] is None
    assert CANARY not in dump(body)


def test_a_sent_but_uncited_chunk_that_lost_access_hides_the_whole_answer(org, subject):
    _, _, _, cited = make_indexed_document(org, texts=["허용된 인용 근거"])
    secret_document, _, _, secret = make_indexed_document(org, texts=[CANARY])
    turn = answer_turn(subject, None, cited, sent=secret)
    restrict(secret_document)

    body = open_conversation(subject, turn.conversation_id)

    assert body["turns"][0]["hidden"] is True
    assert "허용된 인용 근거" not in dump(body)


def test_each_answer_is_judged_on_its_own(org, subject):
    kept_document, _, _, kept = make_indexed_document(org, texts=["남는 답의 근거"])
    lost_document, _, _, lost = make_indexed_document(org, texts=[CANARY])
    first = answer_turn(subject, None, kept, question="첫 질문")
    conversation = conversation_of(first)
    answer_turn(subject, conversation, lost, question="둘째 질문")
    restrict(lost_document)

    turns = turn_bodies(open_conversation(subject, conversation.id))

    assert turns[0]["hidden"] is False and turns[0]["result"]["citations"][0]["paragraphs"][0]["text"] == "남는 답의 근거"
    assert turns[1]["hidden"] is True and turns[1]["question"] == "둘째 질문"


def test_pending_and_failed_turns_show_the_question_and_are_not_hidden(subject):
    first = append_turn(subject, None, TurnResult(question="작성 중 질문", status="pending"))
    conversation = conversation_of(first)
    append_turn(subject, conversation, TurnResult(question="실패한 질문", status="failed"))

    turns = turn_bodies(open_conversation(subject, conversation.id))

    assert [(turns[i]["status"], turns[i]["hidden"], turns[i]["result"]) for i in (0, 1)] == [
        ("pending", False, None),
        ("failed", False, None),
    ]


def test_a_withheld_answer_has_nothing_to_judge_and_stays_visible(subject):
    message = "현재 접근 가능한 자료에서 답변의 근거를 확인하지 못했습니다"
    turn = append_turn(
        subject,
        None,
        TurnResult(question="질문", result_status="withheld", reason="NO_ALLOWED_EVIDENCE", message=message),
    )

    result = open_conversation(subject, turn.conversation_id)["turns"][0]["result"]

    assert result["status"] == "withheld" and result["message"] == message
    assert result["answer"] is None and result["citations"] == [] and result["evidence"] == []


def test_an_evidence_only_answer_lists_evidence_and_hides_when_the_evidence_is_gone(org, subject):
    document, _, _, chunks = make_indexed_document(org, texts=[CANARY])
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

    result = open_conversation(subject, turn.conversation_id)["turns"][0]["result"]
    assert result["citations"] == [] and result["evidence"] == [citations.public_citation(evidence, org.id)]
    assert result["message"] == "오늘 생성 한도에 닿았습니다."

    restrict(document)
    gone = open_conversation(subject, turn.conversation_id)
    assert gone["turns"][0]["hidden"] is True and CANARY not in dump(gone)


def test_a_conversation_of_another_subject_or_an_unknown_id_is_not_found(org, user, subject):
    other, _ = make_member(org)
    theirs = make_conversation(org, other)

    assert open_conversation(subject, theirs.id) is None
    assert open_conversation(subject, uuid.uuid4()) is None


# 질문별 범위(확장 D56)

def scoped_question(org, subject, folder, **document_extra):
    """폴더 안에 열람 가능한 문서가 있어 보이는 폴더를 범위로 지정한 질문 한 건과 그 문서."""
    document, _, _, chunks = make_indexed_document(org, folder=folder, texts=["범위 안 근거"], **document_extra)
    turn = answer_turn(subject, None, chunks, folder_id=folder.id)
    return document, turn


def scope_of(body):
    return body["turns"][0]["scope"]


def test_a_visible_scope_folder_shows_its_current_name_and_never_the_old_one(org, subject):
    folder = make_folder(org, name="옛 구매 규정")
    _, turn = scoped_question(org, subject, folder)
    Folder.objects.filter(pk=folder.pk).update(name="새 구매 규정")

    body = open_conversation(subject, turn.conversation_id)

    assert scope_of(body) == {"folder_id": str(folder.id), "name": "새 구매 규정"}
    assert "옛 구매 규정" not in dump(body)


def test_a_scope_folder_that_became_invisible_shows_neither_id_nor_name(org, subject):
    folder = make_folder(org, name="비공개로 바뀔 폴더")
    document, turn = scoped_question(org, subject, folder)
    restrict(document)

    body = open_conversation(subject, turn.conversation_id)

    assert scope_of(body) == {"folder_id": None, "name": None}
    assert "비공개로 바뀔 폴더" not in dump(body) and str(folder.id) not in dump(body)


def test_a_deleted_scope_folder_shows_neither_id_nor_name(org):
    admin_user, _ = make_member(org, Role.ADMIN)
    admin = Subject(org.id, admin_user.id, None)
    folder = make_folder(org, name="지울 폴더")
    _, turn = scoped_question(org, admin, folder)
    Folder.objects.filter(pk=folder.pk).update(deleted_at=timezone.now())

    body = open_conversation(admin, turn.conversation_id)

    assert scope_of(body) == {"folder_id": None, "name": None}
    assert "지울 폴더" not in dump(body)


def test_a_physically_removed_or_foreign_scope_folder_shows_neither_id_nor_name(org, subject):
    other_org = make_org("다른조직")
    foreign = make_folder(other_org, name="다른 조직 폴더")
    _, foreign_turn = scoped_question(org, subject, make_folder(org))
    from conversations.models import TurnScope

    TurnScope.objects.filter(turn=foreign_turn).update(folder_id=foreign.id)
    gone = append_turn(subject, None, TurnResult(question="사라진 폴더", status="failed", scope_folder_id=uuid.uuid4()))

    for turn in (foreign_turn, gone):
        body = open_conversation(subject, turn.conversation_id)
        assert scope_of(body) == {"folder_id": None, "name": None}
        assert "다른 조직 폴더" not in dump(body)


def test_a_question_without_a_scope_has_a_null_scope(org, subject):
    _, _, _, chunks = make_indexed_document(org)
    turn = answer_turn(subject, None, chunks)

    assert scope_of(open_conversation(subject, turn.conversation_id)) is None


# N1: 호출 횟수(KH01)

class Spy:
    def __init__(self, function):
        self.function = function
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.function(*args, **kwargs)


@pytest.fixture
def spies(monkeypatch):
    chunks_spy, folders_spy = Spy(reopen.allowed_chunks), Spy(reopen.visible_folders)
    monkeypatch.setattr(reopen, "allowed_chunks", chunks_spy)
    monkeypatch.setattr(reopen, "visible_folders", folders_spy)
    return chunks_spy, folders_spy


def conversation_with(org, subject, turn_count):
    conversation, targets = None, []
    for index in range(turn_count):
        folder = make_folder(org)
        document, _, _, chunks = make_indexed_document(org, folder=folder, texts=[f"근거 {index}-가", f"근거 {index}-나"])
        turn = answer_turn(subject, conversation, chunks[:1], sent=chunks[1:], folder_id=folder.id)
        conversation = conversation_of(turn)
        targets.extend(chunk.id for chunk in chunks)
    return conversation, targets


def test_reopening_judges_all_chunks_with_one_allowed_chunks_and_one_visible_folders_call(org, subject, spies):
    chunks_spy, folders_spy = spies
    conversation, targets = conversation_with(org, subject, 6)

    open_conversation(subject, conversation.id)

    assert len(chunks_spy.calls) == 1 and len(folders_spy.calls) == 1
    (scope, ids), _ = chunks_spy.calls[0]
    assert (scope.org_id, scope.user_id, scope.folder_id) == (org.id, subject.user_id, None)
    assert sorted(ids) == sorted(targets)
    (folder_scope,), _ = folders_spy.calls[0]
    assert (folder_scope.org_id, folder_scope.user_id, folder_scope.folder_id) == (org.id, subject.user_id, None)


def test_the_query_count_does_not_grow_with_the_number_of_turns(org, subject):
    small, _ = conversation_with(org, subject, 1)
    large, _ = conversation_with(org, subject, 8)

    with CaptureQueriesContext(connection) as small_queries:
        open_conversation(subject, small.id)
    with CaptureQueriesContext(connection) as large_queries:
        open_conversation(subject, large.id)

    assert len(small_queries) == len(large_queries)


def test_nothing_to_judge_means_no_acl_call(subject, spies):
    chunks_spy, folders_spy = spies
    first = append_turn(subject, None, TurnResult(question="작성 중 질문", status="pending"))

    open_conversation(subject, first.conversation_id)

    assert chunks_spy.calls == [] and folders_spy.calls == []


def test_a_department_member_reads_a_department_answer_and_loses_it_with_the_membership(org):
    from organizations.models import DepartmentMembership

    department = make_department(org, "구매팀")
    user, _ = make_member(org)
    DepartmentMembership.objects.create(org=org, department=department, user=user)
    subject = Subject(org.id, user.id, None)
    document, _, _, chunks = make_indexed_document(org, texts=[CANARY], visibility="DEPARTMENTS", departments=[department])
    turn = answer_turn(subject, None, chunks)
    assert open_conversation(subject, turn.conversation_id)["turns"][0]["hidden"] is False

    DepartmentMembership.objects.filter(org=org, user=user).delete()

    body = open_conversation(subject, turn.conversation_id)
    assert body["turns"][0]["hidden"] is True and CANARY not in dump(body)
