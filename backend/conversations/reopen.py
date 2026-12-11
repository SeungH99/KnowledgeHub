"""대화 다시 열기와 재판정(시스템 아키텍처 3.3·3.4, API 명세서 4.1절, 화면정의서 DR1-2, 확장 D56, eng 2회차 D3·D5).

열 때마다 답마다 재판정한다. 규칙은 응답 커밋과 같다(현재 열람 ACL + 활성 색인 소속). 답마다 대상은 모델에 보낸 청크 ∪ 인용 ∪ 근거 청크이고,
하나라도 허용 밖이면(권한을 잃었거나 재색인·교체로 활성 색인에서 빠졌거나) 그 답 전체를 가린다. 가린 답은 본문·인용·인용 사본이 없다.

호출은 대화 전체에서 `search.allowed_chunks` 1회, `search.visible_folders` 1회다. 턴이 늘어도 질의 수가 늘지 않는다.
질문별 범위는 폴더 ID만 저장돼 있어(이름 사본 없음) 지금 보이는 폴더면 현재 이름을, 아니면(지운·숨은·다른 조직 폴더 모두) 이름도 ID도 없이
낸다. 화면은 "범위를 지정한 질문"으로 보인다.
"""

from uuid import UUID

from conversations import citations
from conversations.models import Conversation, Turn, TurnScope, TurnStatus
from config.timeformat import iso
from search.api import allowed_chunks, visible_folders
from search.scope import AccessScope


def judged_chunk_ids(turn):
    """이 답의 재판정 대상: 보낸 청크 ∪ 인용 ∪ 근거 청크."""
    ids = {UUID(str(chunk_id)) for chunk_id in turn.used_chunk_ids}
    ids.update(UUID(str(chunk_id)) for chunk_id in turn.cited_chunk_ids)
    ids.update(UUID(snapshot["chunk_id"]) for snapshot in turn.citation_snapshots)
    return ids


def open_conversation(subject, conversation_id):
    """대화와 턴의 응답 본문(dict). 주체의 대화가 아니거나 없으면 None(호출하는 쪽이 404)."""
    conversation = Conversation.objects.for_subject(subject).filter(pk=conversation_id).first()
    if conversation is None:
        return None
    turns = list(Turn.objects.filter(conversation_id=conversation.id).order_by("position"))
    folder_ids = dict(TurnScope.objects.filter(turn_id__in=[turn.id for turn in turns]).values_list("turn_id", "folder_id"))
    scope = AccessScope(org_id=subject.org_id, user_id=subject.user_id)

    targets = {turn.id: judged_chunk_ids(turn) for turn in turns if turn.status == TurnStatus.DONE}
    all_ids = set().union(*targets.values()) if targets else set()
    allowed = set(allowed_chunks(scope, list(all_ids)).values_list("id", flat=True)) if all_ids else set()

    needed_folders = set(folder_ids.values())
    names = dict(visible_folders(scope).filter(id__in=needed_folders).values_list("id", "name")) if needed_folders else {}

    return {
        "id": str(conversation.id),
        "title": conversation.title,
        "updated_at": iso(conversation.updated_at),
        "turns": [turn_body(turn, subject.org_id, folder_ids.get(turn.id), names, targets, allowed) for turn in turns],
    }


def turn_body(turn, org_id, folder_id, names, targets, allowed):
    hidden = turn.id in targets and not targets[turn.id] <= allowed
    result = None
    if turn.status == TurnStatus.DONE and not hidden:
        result = result_body(turn, org_id)
    return {
        "id": str(turn.id),
        "position": turn.position,
        "status": turn.status,
        "question": turn.question,
        "scope": scope_body(folder_id, names),
        "hidden": hidden,
        "result": result,
    }


def scope_body(folder_id, names):
    if folder_id is None:
        return None
    if folder_id in names:
        return {"folder_id": str(folder_id), "name": names[folder_id]}
    return {"folder_id": None, "name": None}


def result_body(turn, org_id):
    """API 명세서 4절 `result`와 같은 모양(질의 기록에만 있는 `retrieval_path`, `decided_at`은 뺀다)."""
    snapshots = turn.citation_snapshots
    return {
        "query_id": str(turn.query_record_id) if turn.query_record_id else None,
        "status": turn.result_status,
        "reason": turn.reason,
        "message": turn.message,
        "answer": {"blocks": turn.answer_blocks} if turn.answer_blocks is not None else None,
        "citations": [citations.public_citation(s, org_id) for s in snapshots if s["kind"] == "citation"],
        "evidence": [citations.public_citation(s, org_id) for s in snapshots if s["kind"] == "evidence"],
    }
