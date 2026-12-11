"""질의 처리 시험 도우미. 요청 스레드 단계(`start_query`)와 처리 스레드 본문(`process_query`)을 같은 스레드에서 차례로 돌려 이벤트를 모은다."""

from answers.service import process_query, start_query
from conversations.models import Turn
from conversations.subject import Subject
from tests.conversation_helpers import make_member
from tests.factories import make_org


def make_subject(org, role="MEMBER"):
    user, _ = make_member(org, role)
    return Subject(org.id, user.id, None)


def run_query(subject, question, provider, *, conversation=None, scope_folder_id=None, client_ip="10.0.0.1", request_id="req-test"):
    """질의 한 건을 끝까지 돌린다. (작업, 이벤트 목록 [(이름, 데이터)])를 돌려준다."""
    job = start_query(
        subject, question=question, conversation=conversation, scope_folder_id=scope_folder_id, client_ip=client_ip, request_id=request_id
    )
    events = []
    process_query(job, lambda name, data: events.append((name, data)), provider=provider)
    return job, events


def result_of(events):
    """마지막 종료 이벤트(result 또는 error)의 (이름, 데이터)."""
    name, data = events[-1]
    assert name in ("result", "error"), events
    return name, data


def stored_turn(job):
    return Turn.objects.get(pk=job.turn_id)


__all__ = ["make_org", "make_subject", "result_of", "run_query", "stored_turn"]
