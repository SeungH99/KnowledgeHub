"""주체 `(org, user, visit)` 범위 매니저(시스템 아키텍처 2절, 3.3, API 명세서 4.1절 Outside #3). 대화 조회는 이 한 곳을 거친다."""

from pathlib import Path

import pytest

from conversations.models import Conversation
from conversations.subject import Subject, UnscopedConversationQuery
from organizations.models import Role
from tests.conversation_helpers import make_conversation, make_member, make_turn, make_visit
from tests.factories import make_membership, make_org

pytestmark = pytest.mark.django_db

BACKEND = Path(__file__).resolve().parent.parent


@pytest.fixture
def org():
    return make_org("가상조직")


def ids(queryset):
    return set(queryset.values_list("id", flat=True))


def test_a_subject_sees_its_own_conversations(org):
    user, _ = make_member(org)
    mine = make_conversation(org, user)

    assert ids(Conversation.objects.for_subject(Subject(org.id, user.id, None))) == {mine.id}


def test_a_subject_does_not_see_another_users_conversation_in_the_same_organization(org):
    user, _ = make_member(org)
    other, _ = make_member(org)
    make_conversation(org, other)

    assert not Conversation.objects.for_subject(Subject(org.id, user.id, None)).exists()


def test_a_subject_does_not_see_its_own_conversation_of_another_organization(org):
    other_org = make_org("다른조직")
    user, _ = make_member(org)
    make_membership(other_org, user)
    make_conversation(other_org, user)

    assert not Conversation.objects.for_subject(Subject(org.id, user.id, None)).exists()


def test_a_subject_sees_only_the_conversations_of_its_own_visit(org):
    user, _ = make_member(org, Role.DEMO)
    first, second = make_visit(org, user), make_visit(org, user)
    mine = make_conversation(org, user, first)
    make_conversation(org, user, second)

    assert ids(Conversation.objects.for_subject(Subject(org.id, user.id, first.id))) == {mine.id}


def test_a_subject_without_a_visit_does_not_see_visit_conversations_and_the_reverse(org):
    user, _ = make_member(org, Role.DEMO)
    visit = make_visit(org, user)
    with_visit = make_conversation(org, user, visit)
    without_visit = make_conversation(org, user)

    assert ids(Conversation.objects.for_subject(Subject(org.id, user.id, None))) == {without_visit.id}
    assert ids(Conversation.objects.for_subject(Subject(org.id, user.id, visit.id))) == {with_visit.id}


@pytest.mark.parametrize("call", ["all", "filter", "get", "count", "exists", "first"])
def test_an_unscoped_query_on_the_default_manager_raises(org, call):
    arguments = {"filter": {"title": "가상"}, "get": {"title": "가상"}}.get(call, {})

    with pytest.raises(UnscopedConversationQuery):
        getattr(Conversation.objects, call)(**arguments)


def test_the_unscoped_manager_is_for_workers_and_tests_only(org):
    user, _ = make_member(org)
    make_conversation(org, user)

    assert Conversation.unscoped.count() == 1
    production = [
        relative
        for relative in (path.relative_to(BACKEND).as_posix() for path in BACKEND.rglob("*.py"))
        if not relative.startswith(("tests/", "node_modules/")) and "/migrations/" not in relative
        if "Conversation.unscoped" in (BACKEND / relative).read_text(encoding="utf-8")
    ]
    assert production == []


def test_the_default_manager_is_the_unscoped_one_so_framework_paths_work_while_objects_stays_scoped(org):
    user, _ = make_member(org)
    conversation = make_conversation(org, user)
    turn = make_turn(conversation)

    assert Conversation._default_manager is Conversation.unscoped
    # 모델 검증(유일 제약 검사)과 FK 검증은 기본 매니저를 쓴다.
    conversation.full_clean()
    turn.full_clean()
    with pytest.raises(UnscopedConversationQuery):
        Conversation.objects.all()
    assert Conversation.objects.for_subject(Subject(org.id, user.id, None)).count() == 1
