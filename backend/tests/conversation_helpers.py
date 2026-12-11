"""대화 시험 도우미. 서비스를 거치지 않고 대화·턴·질문별 범위 행을 직접 만든다. 이름과 질문은 모두 가상이다."""

import itertools

from conversations.models import Conversation, Turn, TurnScope
from organizations.models import DemoVisit, Role
from tests.factories import make_membership, make_user

_counter = itertools.count(1)


def make_member(org, role=Role.MEMBER, username=None):
    """조직의 멤버 사용자 한 명. (사용자, 멤버십)을 돌려준다."""
    user = make_user(username)
    return user, make_membership(org, user, role)


def make_visit(org, user):
    """체험 계정의 방문 세션 행. 사용자는 이 조직의 DEMO 멤버여야 한다."""
    return DemoVisit.objects.create(org=org, user=user)


def make_conversation(org, user, visit=None, *, title=None, updated_at=None):
    conversation = Conversation.unscoped.create(
        org=org, user=user, demo_visit=visit, title=title or f"가상 대화 {next(_counter)}"
    )
    if updated_at is not None:
        Conversation.unscoped.filter(pk=conversation.pk).update(updated_at=updated_at)
        conversation.refresh_from_db()
    return conversation


def make_turn(conversation, *, position=None, question=None, status="done", result_status="withheld", **extra):
    """턴 행 하나. 위치를 주지 않으면 그 대화의 다음 위치다."""
    if position is None:
        position = Turn.objects.filter(conversation=conversation).count()
    if status != "done":
        result_status = None
    return Turn.objects.create(
        org_id=conversation.org_id,
        conversation=conversation,
        position=position,
        question=question or f"가상 질문 {next(_counter)}",
        status=status,
        result_status=result_status,
        **extra,
    )


def make_turn_scope(turn, folder_id):
    return TurnScope.objects.create(org_id=turn.org_id, turn=turn, folder_id=folder_id)
