"""응답 커밋(시스템 아키텍처 3.4·4.3, ERD 4절, eng 2회차 D10, eng 3회차 D19).

`Conversation` 행만 FOR UPDATE로 잠그고(D10, `DailySpend`는 건드리지 않는다. 정산은 이 앞에서 따로 커밋됐다), 재판정 쿼리 1회로 실제로 조립해 보낸 청크
`sent[]`와 근거 목록을 현재 열람 ACL과 활성 색인으로 다시 판정한다. 보낸 청크 중 하나라도 불허면 답 전체를 버리고 남은 허용 근거가 있으면
`evidence_only`(`PERMISSION_CHANGED`), 없으면 `withheld`다. 이어 `QueryRecord`, 턴 완료(`settle_turn`, 대화가 지워졌으면 턴만 건너뜀), `GenerationCall`을 쓴다.
`QueryRecord.used_chunk_ids`와 턴의 `used_chunk_ids`에는 재판정을 통과한 보낸 청크만 넣는다.
"""

from dataclasses import dataclass, field
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from answers.generation import ANSWERED_REASON, EVIDENCE_MESSAGES, WITHHELD_MESSAGE, WITHHELD_REASON, session_ref_of
from answers.models import GenerationCall, GenerationOutcome, QueryRecord, QueryStatus, RetrievalPath
from conversations import citations
from conversations.models import ResultStatus, Turn
from conversations.reopen import result_body
from conversations.services import TurnResult, lock_conversation, settle_turn
from config.timeformat import iso
from search.api import allowed_chunks
from search.scope import AccessScope

PERMISSION_CHANGED = "PERMISSION_CHANGED"


@dataclass(frozen=True)
class CallInfo:
    """Claude를 실제로 부른 호출의 기록 재료."""

    response: object
    cost_reserved: int
    cost_actual: int
    visit_id: UUID | None

    @property
    def session_ref(self):
        return session_ref_of(self.visit_id) if self.visit_id is not None else None


@dataclass
class Decision:
    """처리 스레드가 정한 결과. 응답 커밋이 재판정으로 한 번 더 걸러 확정한다."""

    status: str
    reason: str
    assembled: list = field(default_factory=list)  # 모델에 보낸 청크(sent[] 순서). 호출하지 않았으면 비어 있다
    evidence: list = field(default_factory=list)
    blocks: list | None = None
    cited_ids: list = field(default_factory=list)
    call: CallInfo | None = None
    outcome: str | None = None  # GenerationCall.outcome. 성공한 답이면 None(OK)

    @classmethod
    def withheld(cls, assembled=(), call=None, outcome=None):
        return cls(ResultStatus.WITHHELD, WITHHELD_REASON, list(assembled), [], None, [], call, outcome)

    @classmethod
    def evidence_only(cls, reason, evidence, assembled=(), call=None, outcome=None):
        return cls(ResultStatus.EVIDENCE_ONLY, reason, list(assembled), list(evidence), None, [], call, outcome)

    @classmethod
    def answered(cls, verified, assembled, call):
        return cls(ResultStatus.ANSWERED, ANSWERED_REASON, list(assembled), [], verified.blocks, verified.cited_chunk_ids, call, None)


def commit_response(job, decision):
    """재판정과 저장을 한 트랜잭션으로 하고 `result` 이벤트 데이터(API 명세서 4절 응답 모양)를 돌려준다."""
    subject = job.subject
    scope = AccessScope(org_id=subject.org_id, user_id=subject.user_id)
    with transaction.atomic():
        conversation = lock_conversation(subject, job.conversation_id)
        decided_at = timezone.now()
        state = _rejudge(scope, decision)
        snapshots = _snapshots(state)
        used_chunk_ids = [item.chunk.id for item in state.sent_allowed]
        record = QueryRecord.objects.create(
            org_id=subject.org_id,
            user_id=subject.user_id,
            request_id=job.request_id,
            status=QueryStatus(state.status.upper()),
            used_chunk_ids=used_chunk_ids,
            decided_at=decided_at,
            retrieval_path=RetrievalPath.HYBRID,
        )
        message = {ResultStatus.WITHHELD: WITHHELD_MESSAGE, ResultStatus.EVIDENCE_ONLY: EVIDENCE_MESSAGES.get(state.reason)}.get(state.status)
        result = TurnResult(
            question=job.question,
            status="done",
            result_status=state.status,
            reason=state.reason,
            message=message,
            answer_blocks=state.blocks,
            cited_chunk_ids=state.cited_ids,
            citation_snapshots=snapshots,
            used_chunk_ids=used_chunk_ids,
            query_record_id=record.id,
        )
        turn = settle_turn(subject, job.turn_id, result) if conversation is not None else None
        if decision.call is not None:
            _record_call(subject, record, decision, state)
    if turn is None:
        # 생성 중 대화가 지워졌다. 턴은 저장되지 않았지만 응답은 그대로 보낸다(질의 기록과 호출 기록은 커밋됐다, D10).
        turn = Turn(
            query_record_id=record.id,
            result_status=state.status,
            reason=state.reason,
            message=message,
            answer_blocks=state.blocks,
            citation_snapshots=snapshots,
        )
    body = result_body(turn, subject.org_id)
    body["retrieval_path"] = RetrievalPath.HYBRID.value.lower()
    body["decided_at"] = iso(decided_at)
    return body


@dataclass
class _Rejudged:
    status: str
    reason: str
    blocks: list | None
    cited_ids: list
    sent_allowed: list
    evidence: list
    discarded: bool


def _rejudge(scope, decision):
    """재판정 쿼리 1회: 보낸 청크와 근거 목록을 한 번에 현재 ACL로 다시 판정한다(4.3)."""
    sent_ids = [item.chunk.id for item in decision.assembled]
    check_ids = list(dict.fromkeys(sent_ids + [item.chunk.id for item in decision.evidence]))
    allowed = set(allowed_chunks(scope, check_ids).values_list("id", flat=True)) if check_ids else set()
    sent_allowed = [item for item in decision.assembled if item.chunk.id in allowed]
    evidence = [item for item in decision.evidence if item.chunk.id in allowed]
    status, reason, blocks, cited_ids = decision.status, decision.reason, decision.blocks, decision.cited_ids
    discarded = len(sent_allowed) != len(decision.assembled)
    if discarded and status != ResultStatus.WITHHELD:
        # 보낸 청크가 응답 커밋 전에 철회됐다: 답 전체 폐기. 남은 허용 근거가 있으면 근거 전용, 없으면 중립 보류.
        blocks, cited_ids = None, []
        evidence = sent_allowed[: settings.QUERY_EVIDENCE_MAX]
        status, reason = (ResultStatus.EVIDENCE_ONLY, PERMISSION_CHANGED) if evidence else (ResultStatus.WITHHELD, WITHHELD_REASON)
    elif discarded:
        evidence = []
    if status == ResultStatus.EVIDENCE_ONLY and not evidence:
        status, reason = ResultStatus.WITHHELD, WITHHELD_REASON
    if status == ResultStatus.WITHHELD:
        blocks, cited_ids, evidence = None, [], []
    return _Rejudged(status, reason, blocks, cited_ids, sent_allowed, evidence, discarded)


def _snapshots(state):
    by_id = {item.chunk.id: item for item in state.sent_allowed}
    snapshots = [citations.build_snapshot(by_id[chunk_id].chunk, f"c{index}") for index, chunk_id in enumerate(state.cited_ids, start=1)]
    if state.status == ResultStatus.EVIDENCE_ONLY:
        snapshots += [
            citations.build_snapshot(item.chunk, f"e{index}", kind="evidence") for index, item in enumerate(state.evidence, start=1)
        ]
    return snapshots


def _record_call(subject, record, decision, state):
    call, response = decision.call, decision.call.response
    outcome = decision.outcome or GenerationOutcome.OK
    if state.discarded and decision.status == ResultStatus.ANSWERED:
        outcome = GenerationOutcome.DISCARDED_PERMISSION_CHANGED
    usage = response.usage
    GenerationCall.objects.create(
        org_id=subject.org_id,
        query_record=record,
        requested_model=settings.GENERATION_MODEL,
        response_model=response.response_model,
        outcome=outcome,
        provider_response_id=response.response_id,
        input_tokens=usage.input_tokens if usage else None,
        output_tokens=usage.output_tokens if usage else None,
        cost_reserved=call.cost_reserved,
        cost_actual=call.cost_actual,
        session_ref=call.session_ref,
    )
