"""대화 쓰기 서비스(ERD 2.5·4절, 시스템 아키텍처 2절). 턴 쓰기는 `append_turn` 하나만이다.

`answers`가 질의 시작(`start_turn`)과 응답 커밋(`settle_turn`) 트랜잭션 안에서 호출한다(아키텍처 4.1·4.3). 이 함수들은 질의를 처리하지 않는다. 질문, 범위, 답, 인용 사본 같은
저장할 값을 받아 쓸 뿐이다. 잠금 순서는 `Conversation` 행 하나다(ERD 4절, D10).
"""

from dataclasses import dataclass, field
from uuid import UUID

from django.db import transaction
from django.db.models import Max
from django.db.models.functions import Now

from conversations import citations
from conversations.models import Conversation, ResultStatus, Turn, TurnScope, TurnStatus

TITLE_LENGTH = 40


@dataclass(frozen=True)
class TurnResult:
    """저장할 턴 한 건. 이후 질의 처리(이슈 9)가 만드는 값과 같은 모양이다."""

    question: str
    status: str = TurnStatus.DONE
    scope_folder_id: UUID | None = None
    result_status: str | None = None
    reason: str | None = None
    message: str | None = None
    answer_blocks: list | None = None
    cited_chunk_ids: list = field(default_factory=list)
    citation_snapshots: list = field(default_factory=list)
    used_chunk_ids: list = field(default_factory=list)
    query_record_id: UUID | None = None


def title_of(question):
    """대화 제목: 첫 질문의 앞부분(모델 호출 없음, DR25). 공백은 한 칸으로 모은다."""
    return " ".join(question.split())[:TITLE_LENGTH].strip()


def validate_result(result):
    if result.status not in TurnStatus.values:
        raise ValueError(f"알 수 없는 턴 상태입니다: {result.status!r}")
    if not result.question.strip():
        raise ValueError("질문이 비어 있습니다.")
    if result.status == TurnStatus.DONE and result.result_status not in ResultStatus.values:
        raise ValueError("완료한 턴은 result_status가 있어야 합니다.")
    for snapshot in result.citation_snapshots:
        citations.validate_snapshot(snapshot)
    cited = [UUID(str(chunk_id)) for chunk_id in result.cited_chunk_ids]
    from_snapshots = [
        UUID(snapshot["chunk_id"]) for snapshot in result.citation_snapshots if snapshot["kind"] == "citation"
    ]
    if cited != from_snapshots:
        raise ValueError("인용 청크 ID가 인용 사본과 맞지 않습니다.")


def append_turn(subject, conversation, result):
    """대화 끝에 턴을 더하고 쓴 Turn을 돌려준다(모든 턴 삽입의 유일한 경로. 진행 중 턴은 `start_turn`, 완료는 `settle_turn`). `conversation`이 None이면 첫 질문이라 대화를 함께 만든다.

    대화 행을 FOR UPDATE로 잠근 뒤 쓴다(D10). 그 사이 대화가 지워졌거나(생성 중 삭제·정리) 주체의 대화가 아니면 아무것도 쓰지 않고
    None을 돌려준다. 호출하는 쪽(응답 커밋)은 그래도 질의 기록은 커밋한다.
    """
    validate_result(result)
    with transaction.atomic():
        if conversation is None:
            locked = Conversation.objects.create_for_subject(subject, title=title_of(result.question))
        else:
            locked = lock_conversation(subject, conversation.pk)
            if locked is None:
                return None
        last = Turn.objects.filter(conversation_id=locked.id).aggregate(last=Max("position"))["last"]
        turn = Turn.objects.create(
            org_id=subject.org_id,
            conversation=locked,
            position=0 if last is None else last + 1,
            status=result.status,
            question=result.question,
            result_status=result.result_status,
            reason=result.reason,
            message=result.message,
            answer_blocks=result.answer_blocks,
            cited_chunk_ids=list(result.cited_chunk_ids),
            citation_snapshots=list(result.citation_snapshots),
            used_chunk_ids=list(result.used_chunk_ids),
            query_record_id=result.query_record_id,
        )
        if result.scope_folder_id is not None:
            TurnScope.objects.create(org_id=subject.org_id, turn=turn, folder_id=result.scope_folder_id)
        Conversation.objects.for_subject(subject).filter(pk=locked.id).update(updated_at=Now())
        return turn


def start_turn(subject, conversation, question, scope_folder_id=None):
    """질문을 받을 때 진행 중 턴(`pending`)을 만든다. 첫 질문이면 대화도 함께 만든다(D12). 대화가 없거나 주체의 것이 아니면 None.

    `append_turn`과 같은 경로라 대화 행을 FOR UPDATE로 잠그고 쓴다. 범위를 지정했으면 `TurnScope`도 같은 트랜잭션에서 저장한다.
    """
    return append_turn(
        subject, conversation, TurnResult(question=question, status=TurnStatus.PENDING, scope_folder_id=scope_folder_id)
    )


def lock_conversation(subject, conversation_id):
    """주체의 대화 행을 FOR UPDATE로 잠그고 돌려준다. 없거나 주체의 것이 아니면 None. 트랜잭션 안에서만 쓴다(응답 커밋의 첫 단계, D10)."""
    return Conversation.objects.for_subject(subject).select_for_update().filter(pk=conversation_id).first()


def settle_turn(subject, turn_id, result):
    """진행 중 턴을 `done`이나 `failed`로 바꾸고 바뀐 Turn을 돌려준다(응답 커밋, 시스템 아키텍처 4.3).

    대화 행을 FOR UPDATE로 잠근 뒤 쓴다(D10). 그 사이 대화가 지워졌거나 주체의 턴이 아니면 아무것도 쓰지 않고 None을 돌려준다.
    호출하는 쪽은 그래도 질의 기록은 커밋한다. `result.question`은 쓰지 않는다(질문 원문은 턴을 만들 때 저장됐다). 진행 중이 아닌 턴은 ValueError다.
    """
    validate_result(result)
    if result.status == TurnStatus.PENDING:
        raise ValueError("진행 중 상태로는 완료할 수 없습니다.")
    with transaction.atomic():
        row = Turn.objects.filter(pk=turn_id, org_id=subject.org_id).values("conversation_id", "status").first()
        if row is None or lock_conversation(subject, row["conversation_id"]) is None:
            return None
        if Turn.objects.filter(pk=turn_id).values_list("status", flat=True).get() != TurnStatus.PENDING:
            raise ValueError("진행 중인 턴만 완료할 수 있습니다.")
        Turn.objects.filter(pk=turn_id).update(
            status=result.status,
            result_status=result.result_status,
            reason=result.reason,
            message=result.message,
            answer_blocks=result.answer_blocks,
            cited_chunk_ids=list(result.cited_chunk_ids),
            citation_snapshots=list(result.citation_snapshots),
            used_chunk_ids=list(result.used_chunk_ids),
            query_record_id=result.query_record_id,
            updated_at=Now(),
        )
        Conversation.objects.for_subject(subject).filter(pk=row["conversation_id"]).update(updated_at=Now())
        return Turn.objects.get(pk=turn_id)


def delete_conversation(subject, conversation_id):
    """대화와 턴을 실제로 지운다(D4). 대화 행을 FOR UPDATE로 잠근 뒤 지워 응답 커밋과 줄 선다(D10). 지웠으면 True, 없으면 False.

    턴과 질문별 범위는 DB의 연쇄 삭제가 지운다. 생성 중이던 턴은 그 응답 커밋이 대화를 못 찾아 저장되지 않는다.
    """
    with transaction.atomic():
        locked = Conversation.objects.for_subject(subject).select_for_update().filter(pk=conversation_id).first()
        if locked is None:
            return False
        locked.delete()
        return True
