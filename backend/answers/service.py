"""질의 처리(시스템 아키텍처 4.1·4.2, 6절). 요청 스레드의 `start_query`와 처리 스레드의 `process_query`로 나뉜다.

`start_query`(스트림 전)는 대화 확인, 진행 중 표시 삽입(429 순서 D23), 첫 질문이면 대화와 진행 중 턴 생성(D12)을 한 트랜잭션에서 한다.
`process_query`(처리 스레드, D9)는 검색 -> 근거 충분성 -> 생성 가능 여부(플래그, 키, 시연 세션 한도, 일일 지출 예약) -> DB 연결 반납 -> Claude 호출 ->
정산 -> 인용 대조 -> 응답 커밋의 순서로 가고, 끝에 종료 이벤트(`result` 또는 `error`) 하나를 낸다. 진행 중 표시와 연결은 종료 이벤트보다 먼저 푼다
(클라이언트가 결과를 받자마자 다음 질문을 보내도 429가 나지 않게).

판정 순서의 근거 상태는 `search.api`(ACL 한 곳)만 거친다. 질문 원문은 로그에 남기지 않는다(OPEN-10).
"""

import logging
import traceback
from dataclasses import dataclass
from types import SimpleNamespace
from uuid import UUID

from django.conf import settings
from django.db import connections, transaction
from django.db.models.functions import Now

from answers import inprogress
from answers.assemble import build_request, load_chunks, sent_of
from answers.commit import CallInfo, Decision, commit_response
from answers.generation import PROVIDER_FAILURES, session_ref_of
from answers.models import GenerationCall, GenerationOutcome
from answers.providers.backend import ProviderNotConfigured, get_provider
from answers.providers.base import Outcome
from answers.spend import cost_micro_usd, estimate_worst_case, reserve, settle
from answers.verify import CHECK_FAILED, verify
from config.api_exceptions import ProblemError
from config.problems import problem_body
from conversations.models import Conversation, Turn, TurnStatus
from conversations.services import TurnResult, settle_turn, start_turn
from organizations.models import DemoVisit
from rest_framework.exceptions import NotAuthenticated, NotFound
from search.api import candidates
from search.scope import AccessScope
from search.sufficiency import judge

logger = logging.getLogger("knowledgehub.answers")

STAGES = {"searching": "근거 검색", "generating": "답변 작성", "verifying": "인용 확인"}


@dataclass(frozen=True)
class QueryJob:
    """요청 스레드가 처리 스레드에 넘기는 값. 질문 원문은 처리 중 턴에서 다시 읽지 않고 여기 둔다."""

    subject: object
    conversation_id: UUID
    turn_id: UUID
    in_progress_id: UUID
    question: str
    scope_folder_id: UUID | None
    request_id: str
    slot: object = None  # 처리 스레드 자리(`stream.Slot`). 스레드가 끝나거나 `abort_query`가 돌려준다


def _lock_visit(subject):
    """체험 계정의 방문 행을 잠그고 아직 있는지 확인한다(질의 시작 트랜잭션의 첫 단계). 없으면 만료된 시연 세션과 같은 401이다.

    매일 정리의 방문 정리(`conversations/cleanup.py`)가 같은 행을 FOR UPDATE로 잠그고 지운다. 이 잠금이 없으면 지우는 중에 들어온 진행 중 표시 삽입이
    잠금을 기다렸다가 방문이 사라진 뒤 외래 키 위반이 된다. 잠금이 있으면 정리가 먼저 지웠을 때 여기서 401이고, 질의 시작이 먼저면 정리가 기다렸다가 새 활동을 보고 지우지 않는다.
    """
    exists = (
        DemoVisit.objects.select_for_update(no_key=True)
        .filter(pk=subject.visit_id, org_id=subject.org_id, user_id=subject.user_id)
        .exists()
    )
    if not exists:
        raise NotAuthenticated()


def start_query(subject, *, question, conversation, scope_folder_id, client_ip, request_id, acquire_slot=None):
    """스트림 전 단계. 대화가 없으면 NotFound, 진행 중 생성이나 앱 한도면 ProblemError(429)다. 아무것도 커밋하지 않은 채 오류가 나고 얻은 자리도 돌려준다.

    `acquire_slot`(처리 스레드 자리를 얻어 `Slot`이나 None을 돌려주는 함수)은 자기 진행 중 행 확인 뒤에 불린다(D23: 앱 한도는 자기 행 다음).
    """
    slots = []

    def gate():
        slot = acquire_slot()
        if slot is None:
            return False
        slots.append(slot)
        return True

    try:
        with transaction.atomic():
            if subject.visit_id is not None:
                _lock_visit(subject)
            if conversation is not None and not Conversation.objects.for_subject(subject).filter(pk=conversation.pk).exists():
                raise NotFound()
            in_progress = inprogress.begin(subject, client_ip, gate=gate if acquire_slot else None)
            if subject.visit_id is not None:
                DemoVisit.objects.filter(pk=subject.visit_id).update(last_active_at=Now())  # 시연 방문 24시간 정리의 기준(D7)
            turn = start_turn(subject, conversation, question, scope_folder_id)
            if turn is None:
                raise NotFound()
    except BaseException:
        for slot in slots:
            slot.release()
        raise
    return QueryJob(
        subject, turn.conversation_id, turn.id, in_progress.id, question, scope_folder_id, request_id, slots[0] if slots else None
    )


def abort_query(job):
    """`start_query`가 커밋한 뒤 처리 스레드를 띄우지 못했을 때 되돌린다: 진행 중 표시를 지우고 턴을 실패로 닫고 자리를 돌려준다.

    이 시점에는 지출 예약이 없다(예약은 처리 스레드 안에서 한다). 어느 단계가 실패해도 나머지를 계속한다.
    """
    try:
        inprogress.end(job.in_progress_id)
    except Exception:  # noqa: BLE001
        logger.error("진행 중 표시를 지우지 못했습니다 request_id=%s", job.request_id)
    try:
        settle_turn(job.subject, job.turn_id, TurnResult(question=job.question, status=TurnStatus.FAILED, reason="INTERNAL_ERROR"))
    except Exception:  # noqa: BLE001
        logger.error("진행 중 턴을 실패로 닫지 못했습니다 request_id=%s", job.request_id)
    if job.slot is not None:
        job.slot.release()


@dataclass
class _State:
    """처리 중 풀어야 할 것. 예외가 나도 `finally`가 정산과 해제를 한다."""

    reservation: object = None
    charge: int = 0


def release_connections():
    """처리 스레드의 DB 연결을 반납한다(Claude 호출 전, 종료 전). 호출하는 쪽의 트랜잭션 안(시험)에서는 닫지 않는다."""
    for connection in connections.all():
        if not connection.in_atomic_block:
            connection.close()


def process_query(job, emit, provider=None):
    """처리 스레드 본문. 예외를 밖으로 내지 않고 종료 이벤트 하나를 `emit`으로 낸다(질문 원문은 이벤트에 되풀이하지 않는다)."""
    state = _State()
    terminal = None
    try:
        decision = _decide(job, emit, provider, state)
        terminal = ("result", commit_response(job, decision))
    except Exception as error:  # noqa: BLE001 - 어떤 실패도 error 이벤트와 failed 턴으로 닫는다(D12, Outside #5)
        terminal = ("error", _fail(job, error))
    finally:
        _release(job, state)
    if terminal is not None:
        emit(*terminal)


def _fail(job, error):
    code = error.problem_code if isinstance(error, ProblemError) else "INTERNAL_ERROR"
    where = traceback.extract_tb(error.__traceback__)[-1]
    # 예외 문구에는 질문이나 SQL 매개변수가 섞일 수 있어 종류와 위치만 남긴다.
    logger.error("질의 처리에 실패했습니다 request_id=%s code=%s error=%s at=%s:%s", job.request_id, code, type(error).__name__, where.filename, where.lineno)
    try:
        settle_turn(job.subject, job.turn_id, TurnResult(question=job.question, status=TurnStatus.FAILED, reason=code))
    except Exception:  # noqa: BLE001
        logger.error("실패한 턴을 기록하지 못했습니다 request_id=%s", job.request_id)
    _, body = problem_body(SimpleNamespace(request_id=job.request_id), code)
    return {key: body[key] for key in ("code", "request_id", "title", "detail")}


def _release(job, state):
    try:
        inprogress.end(job.in_progress_id)
        if state.reservation is not None:
            settle(state.reservation, state.charge)
    except Exception:  # noqa: BLE001
        logger.error("진행 중 표시나 지출 예약을 풀지 못했습니다 request_id=%s", job.request_id)
    finally:
        release_connections()


def _prior_turns(job):
    """이 턴 앞의 완료한 턴 최근 T개(오래된 것부터). 저장된 턴에서 읽고 요청에서 받지 않는다(D2)."""
    position = Turn.objects.filter(pk=job.turn_id).values_list("position", flat=True).first()
    if position is None:
        return []  # 시작과 검색 사이에 대화가 지워졌다. 이전 턴 없이 끝까지 가고 응답 커밋이 턴 없이 질의 기록만 남긴다(D10)
    rows = Turn.objects.filter(
        org_id=job.subject.org_id, conversation_id=job.conversation_id, position__lt=position, status=TurnStatus.DONE
    ).order_by("-position")[: settings.QUERY_PRIOR_TURNS]
    return list(reversed(rows))


def _decide(job, emit, provider, state):
    subject = job.subject
    scope = AccessScope(org_id=subject.org_id, user_id=subject.user_id, folder_id=job.scope_folder_id)

    emit("stage", {"stage": "searching", "label": STAGES["searching"]})
    prior_turns = _prior_turns(job)
    prior_questions = [turn.question for turn in prior_turns]
    # 검색 질의 = 현재 질문 + 직전 질문 1개(권고안, OPEN-18). 생성 모델로 질문을 재작성하지 않는다.
    query = job.question if not prior_questions else f"{job.question} {prior_questions[-1]}"
    result = candidates(scope, query)

    # 이전 청크: 저장 턴의 인용 청크(오래된 턴부터, 턴 안은 인용 순서)를 지금 ACL과 활성 색인으로 다시 읽는다. 빠진 ID는 조용히 뺀다.
    prior_ids = [chunk_id for turn in prior_turns for chunk_id in turn.cited_chunk_ids]
    prior_loaded = load_chunks(scope, prior_ids)
    prior_loaded = prior_loaded[-settings.QUERY_PRIOR_CHUNKS :] if settings.QUERY_PRIOR_CHUNKS > 0 else []
    taken = {item.chunk.id for item in prior_loaded}
    new_ids = [candidate.chunk_id for candidate in result.candidates if candidate.chunk_id not in taken][: settings.QUERY_NEW_CANDIDATES]
    new_loaded = load_chunks(scope, new_ids)
    assembled = prior_loaded + new_loaded
    evidence = (new_loaded + prior_loaded)[: settings.QUERY_EVIDENCE_MAX]

    verdict = judge(result, prior_allowed=len(prior_loaded))
    if not verdict.sufficient or not assembled:
        return Decision.withheld()

    gate = _gate(job, provider, state, prior_questions, assembled)
    if isinstance(gate, str):
        return Decision.evidence_only(gate, evidence)
    provider, request, reservation = gate

    release_connections()  # Claude 호출 동안 DB 연결을 잡고 있지 않는다(Outside #2)
    emit("stage", {"stage": "generating", "label": STAGES["generating"]})
    state.reservation, state.charge = reservation, reservation.amount  # 호출 중 실패해도 안전한 방향(예약액)으로 정산된다
    response = provider.generate(request)
    cost = _actual_cost(response, reservation)
    state.charge = cost
    settle(reservation, cost)  # 정산은 응답 커밋 앞의 별도 트랜잭션(D19)
    state.reservation = None
    call = CallInfo(response, reservation.amount, cost, subject.visit_id)

    emit("stage", {"stage": "verifying", "label": STAGES["verifying"]})
    if response.outcome is not Outcome.OK:
        reason, outcome = PROVIDER_FAILURES[response.outcome]
        return Decision.evidence_only(reason, evidence, assembled=assembled, call=call, outcome=outcome)
    verified = verify(response.parts, sent_of(assembled))
    if verified.ok:
        return Decision.answered(verified, assembled, call)
    if verified.failure == CHECK_FAILED:
        return Decision.evidence_only(
            "CITATION_CHECK_FAILED", evidence, assembled=assembled, call=call, outcome=GenerationOutcome.CITATION_REJECTED
        )
    return Decision.withheld(assembled=assembled, call=call, outcome=GenerationOutcome.CITATION_REJECTED)


def _actual_cost(response, reservation):
    """정산액. 사용량을 알면 그 값이다. 모르면 요청이 서버에 닿아 과금됐을 수 있는 실패(`possibly_billed`: 시간 초과, 연결 실패, 5xx,
    재시도 중 앞 시도가 그런 경우)는 예약액 전부(안전한 방향), 공급자가 생성 전에 거절한 4xx·429뿐이면 0이다."""
    if response.usage is not None:
        return cost_micro_usd(response.usage)
    return reservation.amount if response.possibly_billed else 0


def _gate(job, provider, state, prior_questions, assembled):
    """생성 가능 여부(4.1 ⑤). 불가면 evidence_only의 reason 문자열, 가능하면 (공급자, 요청, 지출 예약)이다."""
    if not settings.GENERATION_ENABLED:
        return "GENERATION_DISABLED"
    if provider is None:
        try:
            provider = get_provider()
        except ProviderNotConfigured:
            return "PROVIDER_NOT_CONFIGURED"
    if job.subject.visit_id is not None:
        used = GenerationCall.objects.filter(session_ref=session_ref_of(job.subject.visit_id)).count()
        if used >= settings.DEMO_SESSION_GENERATION_LIMIT:
            return "SESSION_QUOTA_REACHED"
    request = build_request(job.question, prior_questions, assembled)
    reservation = reserve(estimate_worst_case(request, settings.GENERATION_MAX_TOKENS))
    if reservation is None:
        return "DAILY_SPEND_CAP_REACHED"
    state.reservation, state.charge = reservation, 0  # 이 뒤 어떤 예외가 나도 finally가 풀어 준다
    return provider, request, reservation


__all__ = ["QueryJob", "abort_query", "process_query", "start_query"]
