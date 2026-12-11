"""다시 열기 종단 시험(KH01 N1): HTTP로 열고, 권한을 잃은·이름이 바뀐·지운 폴더의 옛 이름이 응답 바이트에 0번 나오는지와 호출 횟수를 본다."""

import pytest
from django.utils import timezone

from conversations import citations, reopen
from conversations.models import Conversation
from conversations.services import TurnResult, append_turn
from conversations.subject import Subject
from library.documents.models import Document
from library.folders.models import Folder
from organizations.models import Organization, Role
from tests.document_api import api_url
from tests.factories import make_folder, make_org
from tests.search_helpers import make_indexed_document
from tests.viewer_helpers import reader_client

pytestmark = pytest.mark.django_db

OLD_NAMES = ("옛이름-이름바뀜", "옛이름-권한잃음", "옛이름-지움")


def ask(subject, conversation, folder, question):
    """폴더 안 문서를 인용한 폴더 범위 질문 한 건."""
    document, _, _, chunks = make_indexed_document(subject_org(subject), folder=folder, texts=[f"{question}의 근거"])
    snapshot = citations.build_snapshot(chunks[0], "c1")
    turn = append_turn(
        subject,
        conversation,
        TurnResult(
            question=question,
            result_status="answered",
            reason="GENERATED",
            answer_blocks=[{"text": "답", "citation_ids": ["c1"]}],
            cited_chunk_ids=[chunks[0].id],
            citation_snapshots=[snapshot],
            used_chunk_ids=[chunks[0].id],
            scope_folder_id=folder.id,
        ),
    )
    return document, Conversation.unscoped.get(pk=turn.conversation_id)


def subject_org(subject):
    return Organization.objects.get(pk=subject.org_id)


def test_the_old_names_of_renamed_unseen_and_deleted_folders_never_reach_the_response():
    org = make_org("가상조직")
    client, user = reader_client(org, "reader", Role.MEMBER)
    subject = Subject(org.id, user.id, None)
    renamed, lost, deleted = (make_folder(org, name=name) for name in OLD_NAMES)

    _, conversation = ask(subject, None, renamed, "첫 질문")
    lost_document, _ = ask(subject, conversation, lost, "둘째 질문")
    ask(subject, conversation, deleted, "셋째 질문")

    Folder.objects.filter(pk=renamed.pk).update(name="새이름")
    Document.objects.filter(pk=lost_document.pk).update(visibility="DEPARTMENTS")
    Folder.objects.filter(pk=deleted.pk).update(deleted_at=timezone.now())

    response = client.get(api_url(org, f"conversations/{conversation.id}/"))

    assert response.status_code == 200
    text = response.content.decode()
    assert all(name not in text for name in OLD_NAMES)
    scopes = [turn["scope"] for turn in response.json()["turns"]]
    assert scopes == [
        {"folder_id": str(renamed.id), "name": "새이름"},
        {"folder_id": None, "name": None},
        {"folder_id": None, "name": None},
    ]


def test_a_renamed_visible_folder_shows_only_its_new_name_over_http():
    org = make_org("가상조직")
    client, user = reader_client(org, "reader")
    subject = Subject(org.id, user.id, None)
    folder = make_folder(org, name=OLD_NAMES[0])
    _, conversation = ask(subject, None, folder, "질문")
    Folder.objects.filter(pk=folder.pk).update(name="새이름")

    response = client.get(api_url(org, f"conversations/{conversation.id}/"))

    assert response.json()["turns"][0]["scope"] == {"folder_id": str(folder.id), "name": "새이름"}
    assert OLD_NAMES[0] not in response.content.decode()


def test_opening_over_http_judges_chunks_once_and_folders_once_for_any_number_of_turns(monkeypatch):
    org = make_org("가상조직")
    client, user = reader_client(org, "reader")
    subject = Subject(org.id, user.id, None)
    conversation = None
    for index in range(5):
        _, conversation = ask(subject, conversation, make_folder(org), f"질문 {index}")
    calls = {"chunks": 0, "folders": 0}

    def counting(name, function):
        def wrapper(*args, **kwargs):
            calls[name] += 1
            return function(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(reopen, "allowed_chunks", counting("chunks", reopen.allowed_chunks))
    monkeypatch.setattr(reopen, "visible_folders", counting("folders", reopen.visible_folders))

    response = client.get(api_url(org, f"conversations/{conversation.id}/"))

    assert response.status_code == 200 and len(response.json()["turns"]) == 5
    assert calls == {"chunks": 1, "folders": 1}
