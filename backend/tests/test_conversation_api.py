"""대화 API: 목록(커서), 열기, 삭제(API 명세서 4.1절). 남의·다른 조직·다른 방문 세션 대화는 모든 경로에서 같은 404다."""

import base64
import json
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from conversations import citations
from conversations.models import Conversation, Turn
from conversations.services import TurnResult, append_turn
from conversations.subject import Subject
from organizations.models import DemoVisit, Membership, Role
from tests.api_client import body, csrf_token, new_client, post
from tests.conversation_helpers import make_conversation, make_member, make_turn
from tests.document_api import api_url
from tests.factories import make_membership, make_org, make_user
from tests.search_helpers import make_indexed_document
from tests.viewer_helpers import reader_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


def list_url(org, query=""):
    return api_url(org, "conversations/") + query


def detail_url(org, conversation_id):
    return api_url(org, f"conversations/{conversation_id}/")


def delete(client, org, conversation_id, token="auto"):
    headers = {} if token is None else {"HTTP_X_CSRFTOKEN": csrf_token(client) if token == "auto" else token}
    return client.delete(detail_url(org, conversation_id), **headers)


# 목록

def test_the_list_returns_only_titles_newest_first(org):
    client, user = reader_client(org, "reader")
    now = timezone.now()
    old = make_conversation(org, user, title="옛 대화", updated_at=now - timedelta(hours=2))
    new = make_conversation(org, user, title="새 대화", updated_at=now)
    make_turn(new, question="질문 원문은 목록에 없다")

    response = client.get(list_url(org))

    assert response.status_code == 200
    data = body(response)
    assert [item["id"] for item in data["results"]] == [str(new.id), str(old.id)]
    assert set(data["results"][0]) == {"id", "title", "updated_at"}
    assert data["results"][0]["updated_at"].endswith("Z") and data["next"] is None
    assert response["Cache-Control"] == "no-store"
    assert "질문 원문" not in response.content.decode()


def test_the_list_pages_by_cursor_without_duplicates_or_gaps_even_when_a_new_conversation_arrives(org):
    client, user = reader_client(org, "reader")
    same_moment = timezone.now() - timedelta(hours=1)
    made = [make_conversation(org, user, updated_at=same_moment) for _ in range(4)]
    made.append(make_conversation(org, user, updated_at=same_moment - timedelta(hours=1)))

    first = body(client.get(list_url(org, "?page_size=2")))
    make_conversation(org, user, title="중간에 생긴 새 대화")
    second = body(client.get(list_url(org, f"?page_size=2&cursor={first['next']}")))
    third = body(client.get(list_url(org, f"?page_size=2&cursor={second['next']}")))

    seen = [item["id"] for page in (first, second, third) for item in page["results"]]
    assert sorted(seen) == sorted(str(conversation.id) for conversation in made)
    assert len(first["results"]) == len(second["results"]) == 2 and len(third["results"]) == 1
    assert third["next"] is None


@pytest.mark.parametrize("query", ["?cursor=not-a-cursor", "?cursor=", "?page_size=0", "?page_size=101", "?page_size=abc"])
def test_a_malformed_cursor_or_page_size_is_a_400(org, query):
    client, _ = reader_client(org, "reader")

    response = client.get(list_url(org, query))

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"


def cursor_of(payload):
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


VALID_ID = "11111111-1111-4111-8111-111111111111"
BAD_CURSORS = {
    "non-string timestamp": [1, VALID_ID],
    "non-string id": ["2026-12-11T00:00:00Z", 5],
    "null elements": [None, None],
    "naive timestamp": ["2026-12-11T00:00:00", VALID_ID],
    "not a timestamp": ["yesterday", VALID_ID],
    "not an id": ["2026-12-11T00:00:00Z", "abc"],
    "object payload": {"updated_at": "2026-12-11T00:00:00Z", "id": VALID_ID},
    "scalar payload": 5,
    "string payload": "2026-12-11T00:00:00Z",
    "too short": ["2026-12-11T00:00:00Z"],
    "too long": ["2026-12-11T00:00:00Z", VALID_ID, "x"],
    "not json": b"\xff\xfe",
}


@pytest.mark.parametrize("payload", BAD_CURSORS.values(), ids=BAD_CURSORS.keys())
def test_a_well_formed_base64_cursor_with_a_bad_payload_is_a_400_not_a_500(org, payload):
    client, _ = reader_client(org, "reader")

    response = client.get(list_url(org, f"?cursor={cursor_of(payload)}"))

    assert response.status_code == 400 and body(response)["code"] == "INVALID_INPUT"


def test_the_list_hides_other_users_other_organizations_and_other_visits(org):
    client, user = reader_client(org, "reader")
    mine = make_conversation(org, user)
    other, _ = make_member(org)
    make_conversation(org, other)
    other_org = make_org("다른조직")
    make_membership(other_org, user)
    make_conversation(other_org, user)

    assert [item["id"] for item in body(client.get(list_url(org)))["results"]] == [str(mine.id)]


# 열기

def test_open_returns_the_conversation_with_turns_and_judged_answers(org):
    client, user = reader_client(org, "reader")
    _, _, _, chunks = make_indexed_document(org, texts=["가상 근거 문단"])
    snapshot = citations.build_snapshot(chunks[0], "c1")
    turn = append_turn(
        Subject(org.id, user.id, None),
        None,
        TurnResult(
            question="발주 승인은 누가 하나요?",
            result_status="answered",
            reason="GENERATED",
            answer_blocks=[{"text": "구매팀장입니다.", "citation_ids": ["c1"]}],
            cited_chunk_ids=[chunks[0].id],
            citation_snapshots=[snapshot],
            used_chunk_ids=[chunks[0].id],
        ),
    )

    response = client.get(detail_url(org, turn.conversation_id))

    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    data = body(response)
    assert data["id"] == str(turn.conversation_id) and data["title"] == "발주 승인은 누가 하나요?"
    assert data["turns"][0]["result"]["citations"][0]["paragraphs"] == [{"block_index": 0, "text": "가상 근거 문단"}]
    assert data["turns"][0]["hidden"] is False


@pytest.mark.parametrize("role", [Role.ADMIN, Role.MEMBER])
def test_every_regular_role_can_use_the_conversation_endpoints(org, role):
    client, user = reader_client(org, f"reader-{role}", role)
    conversation = make_conversation(org, user)

    assert client.get(list_url(org)).status_code == 200
    assert client.get(detail_url(org, conversation.id)).status_code == 200
    assert delete(client, org, conversation.id).status_code == 204


# 남의 대화: 다섯 경로가 모두 없는 대화와 같은 404

def hidden_cases(org):
    """(이름, 요청 조직, 대화 ID). 모두 없는 대화와 같은 응답이어야 한다."""
    other, _ = make_member(org)
    elsewhere = make_org("다른조직")
    stranger = make_user("stranger")
    make_membership(elsewhere, stranger)
    return [
        ("남의 대화", org, make_conversation(org, other).id),
        ("다른 조직의 대화(내 조직 경로)", org, make_conversation(elsewhere, stranger).id),
        ("없는 대화", org, uuid.uuid4()),
        ("형식이 틀린 ID", org, "not-a-uuid"),
        ("멤버가 아닌 조직의 대화(그 조직 경로)", elsewhere, make_conversation(elsewhere, stranger).id),
    ]


def test_open_and_delete_answer_every_hidden_case_with_the_same_404(org):
    client, user = reader_client(org, "reader")
    cases = hidden_cases(org)

    for name, request_org, conversation_id in cases:
        opened, deleted = client.get(detail_url(request_org, conversation_id)), delete(client, request_org, conversation_id)
        assert opened.status_code == 404 and deleted.status_code == 404, name
        assert body(opened)["code"] == "NOT_FOUND" and body(deleted)["code"] == "NOT_FOUND", name

    # 남의 대화·다른 조직의 대화는 없는 대화와 본문까지 같다(존재를 드러내지 않는다).
    unknown = body(client.get(detail_url(org, uuid.uuid4())))
    for name, request_org, conversation_id in cases[:2]:
        shown = body(client.get(detail_url(request_org, conversation_id)))
        for volatile in ("request_id", "instance"):
            unknown.pop(volatile, None), shown.pop(volatile, None)
        assert shown == unknown, name


def test_a_hidden_conversation_survives_a_delete_attempt(org):
    client, _ = reader_client(org, "reader")
    other, _ = make_member(org)
    theirs = make_conversation(org, other)
    make_turn(theirs)

    assert delete(client, org, theirs.id).status_code == 404

    assert Conversation.unscoped.filter(pk=theirs.pk).exists() and Turn.objects.filter(conversation=theirs).exists()


@pytest.fixture
def demo(org, settings):
    """체험 계정 하나. 로그인할 때마다 새 방문 세션이 생긴다."""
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


def test_another_visit_session_of_the_same_demo_account_cannot_see_open_or_delete_a_conversation(org, demo):
    user, visit_client = demo
    first, second = visit_client(), visit_client()
    first_visit, second_visit = DemoVisit.objects.order_by("created_at")
    mine = make_conversation(org, user, first_visit)
    theirs = make_conversation(org, user, second_visit)

    assert [item["id"] for item in body(first.get(list_url(org)))["results"]] == [str(mine.id)]
    assert first.get(detail_url(org, mine.id)).status_code == 200
    assert first.get(detail_url(org, theirs.id)).status_code == 404
    assert delete(first, org, theirs.id).status_code == 404
    assert delete(second, org, theirs.id).status_code == 204


def test_a_demo_user_without_a_visit_in_the_session_gets_401_on_every_path(org):
    client, user = reader_client(org, "demo-no-visit", Role.DEMO)
    conversation = make_conversation(org, user)

    for response in (client.get(list_url(org)), client.get(detail_url(org, conversation.id)), delete(client, org, conversation.id)):
        assert response.status_code == 401 and body(response)["code"] == "AUTH_REQUIRED"
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()


def test_a_demo_user_without_a_visit_gets_401_even_for_a_malformed_id(org):
    client, _ = reader_client(org, "demo-no-visit", Role.DEMO)

    for conversation_id in ("not-a-uuid", uuid.uuid4()):
        for response in (client.get(detail_url(org, conversation_id)), delete(client, org, conversation_id)):
            assert response.status_code == 401 and body(response)["code"] == "AUTH_REQUIRED"


def test_a_demo_session_whose_visit_row_is_gone_gets_401(org, demo):
    user, visit_client = demo
    client = visit_client()
    DemoVisit.objects.all().delete()

    assert client.get(list_url(org)).status_code == 401


def test_a_logged_out_request_gets_401_and_a_revoked_member_gets_404(org):
    assert new_client().get(list_url(org)).status_code == 401
    client, user = reader_client(org, "reader")
    conversation = make_conversation(org, user)
    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    assert client.get(list_url(org)).status_code == 404
    assert client.get(detail_url(org, conversation.id)).status_code == 404


# 삭제

def test_delete_removes_the_conversation_and_its_turns_and_a_later_open_is_404(org):
    client, user = reader_client(org, "reader")
    conversation = make_conversation(org, user)
    make_turn(conversation)
    make_turn(conversation)

    response = delete(client, org, conversation.id)

    assert response.status_code == 204 and response.content == b""
    assert not Conversation.unscoped.filter(pk=conversation.pk).exists() and Turn.objects.count() == 0
    assert client.get(detail_url(org, conversation.id)).status_code == 404
    assert body(client.get(list_url(org)))["results"] == []


def test_delete_needs_a_csrf_token_but_no_idempotency_key(org):
    client, user = reader_client(org, "reader")
    conversation = make_conversation(org, user)

    missing = delete(client, org, conversation.id, token=None)

    assert missing.status_code == 403 and body(missing)["code"] == "CSRF_FAILED"
    assert Conversation.unscoped.filter(pk=conversation.pk).exists()
    assert delete(client, org, conversation.id).status_code == 204
