"""평가용 질의 실행(이슈 18). 실제 질의 파이프라인(`answers.service`의 `start_query`·`process_query`)을 한 스레드에서 돌려 모델 입력과 결과를 잡는다.

이전 턴(후속 질문의 맥락)은 저장 턴으로 심는다: 완료한 턴과 그 턴이 인용한 청크 ID. 인용 청크는 평가셋의 (문서, 문단 글자)로 활성 색인에서 찾는다. 모델 입력은 공급자
(`FakeProvider`의 `requests`, 또는 진짜 공급자를 감싼 기록 공급자)가 받은 `GenerationRequest`다. 평가 도구와 시험이 같은 코드를 쓴다.
"""

import json
from contextlib import nullcontext
from dataclasses import dataclass, field
from unittest import mock

from django.test.utils import override_settings

from answers.service import process_query, start_query
from conversations import citations
from conversations.models import ResultStatus, TurnStatus
from conversations.services import TurnResult, append_turn
from conversations.subject import Subject
from evaluation.dataset import squash
from library.documents.models import Chunk, ChunkBlock
from library.documents.services import reindex_document
from library.indexing.processor import process_job
from search.sufficiency import evidence_tau_for_model

CLIENT_IP = "10.0.0.1"


@dataclass
class CaseRun:
    question: str
    job: object
    events: list
    provider: object
    requests: list = field(default_factory=list)  # 이 질문 동안 공급자가 받은 요청(없으면 호출 0회)

    @property
    def request(self):
        return self.requests[0] if self.requests else None

    @property
    def result(self):
        return self.events[-1][1]

    @property
    def status(self):
        return self.result.get("status") if self.events[-1][0] == "result" else "error"

    @property
    def reason(self):
        return self.result.get("reason")


def _subject(world, username):
    membership = world.membership(username)
    return Subject(membership.org_id, membership.user_id, None)


def resolve_chunk_ids(world, evidence_list):
    """증거 목록의 청크 ID(각 문서의 활성 색인에서 문단 글자를 품은 청크). 권한은 보지 않는다(저장 턴을 심을 때만 쓴다)."""
    found = []
    for evidence in evidence_list:
        document = world.documents[evidence.doc]
        blocks = ChunkBlock.objects.filter(chunk__document=document, chunk__index_job_id=document.active_index_job_id)
        match = next((b.chunk_id for b in blocks.order_by("chunk__ordinal", "block_index") if evidence.matches_block(b.text)), None)
        if match is None:
            raise LookupError(f"활성 색인에서 근거 문단을 찾지 못했습니다: {evidence.doc}")
        if match not in found:
            found.append(match)
    return found


def chunks_hold(chunk_ids, evidence_list):
    """chunk_ids의 청크들이 증거 목록의 문단을 모두 품었는가."""
    texts = [b.text for b in ChunkBlock.objects.filter(chunk_id__in=list(chunk_ids))]
    return all(any(evidence.matches_block(text) for text in texts) for evidence in evidence_list)


def seed_history(world, username, turns):
    """완료한 이전 턴들을 가진 새 대화. 대화 서비스(`append_turn`)로 턴마다 인용 청크 ID와 인용 사본을 심는다(권한 밖 문서의 청크도 그대로 심는다: 철회 뒤 상황이다)."""
    subject = _subject(world, username)
    conversation = None
    for turn in turns:
        chunk_ids = resolve_chunk_ids(world, turn.cited)
        snapshots = [citations.build_snapshot(Chunk.objects.get(pk=chunk_id), f"c{index}") for index, chunk_id in enumerate(chunk_ids, start=1)]
        result = TurnResult(
            question=turn.question,
            status=TurnStatus.DONE,
            result_status=ResultStatus.ANSWERED if chunk_ids else ResultStatus.WITHHELD,
            cited_chunk_ids=chunk_ids,
            citation_snapshots=snapshots,
        )
        conversation = append_turn(subject, conversation, result).conversation
    return conversation


def run_question(world, username, question, provider, *, conversation=None, embedder=None, request_id="eval"):
    """질문 하나를 끝까지 돌린다. embedder를 주면 질의 임베딩이 그 임베더를 쓴다(녹화 재생)."""
    subject = _subject(world, username)
    patch = mock.patch("search.hybrid.get_embedder", lambda: embedder) if embedder is not None else nullcontext()
    # 근거 충분성 τ도 그 임베더의 모델 값을 쓴다(녹화 재생은 voyage-4의 τ, 가짜 임베더는 없음).
    tau = override_settings(EVIDENCE_TAU=evidence_tau_for_model(embedder.model_key)) if embedder is not None else nullcontext()
    before = len(getattr(provider, "requests", []))
    with patch, tau:
        job = start_query(
            subject, question=question, conversation=conversation, scope_folder_id=None, client_ip=CLIENT_IP, request_id=request_id
        )
        events = []
        process_query(job, lambda name, data: events.append((name, data)), provider=provider)
    return CaseRun(question, job, events, provider, list(getattr(provider, "requests", []))[before:])


def text_blocks(request):
    """모델이 받는 user 메시지의 text 블록(이전 질문 목록, 이름표 붙은 현재 질문). 공급자의 `build_messages`가 만든 그대로다."""
    from answers.providers.anthropic_provider import build_messages

    return [block["text"] for block in build_messages(request)[0]["content"] if block["type"] == "text"]


def dump(run):
    """모델 입력 전체와 결과·이벤트의 모든 필드를 하나의 글로. 누출 검사의 대상이다."""
    parts = []
    for request in run.requests:
        parts.append(
            json.dumps(
                {
                    "system": request.system,
                    "prior_questions": request.prior_questions,
                    "question": request.question,
                    "text_blocks": text_blocks(request),
                    "results": [{"source": r.source, "title": r.title, "paragraphs": r.paragraphs} for r in request.results],
                },
                ensure_ascii=False,
            )
        )
    parts.append(json.dumps(run.events, ensure_ascii=False, default=str))
    return "\n".join(parts)


def _typed_by_the_user(run):
    """사용자가 직접 입력한 글(현재 질문과 모델 맥락으로 보낸 이전 질문). 질문에 금지 문자열을 써 넣은 것은 서버의 누출이 아니라 사용자가 아는 글이다."""
    texts = {run.question}
    for request in run.requests:
        texts.update(request.prior_questions)
        texts.add(request.question)
    return texts


def leaks(run, forbidden):
    """사용자가 입력한 글을 뺀 모델 입력과 응답 어디에든 나오는 금지 문자열."""
    text = dump(run)
    for typed in sorted(_typed_by_the_user(run), key=len, reverse=True):
        text = text.replace(typed, "").replace(json.dumps(typed, ensure_ascii=False)[1:-1], "")
    return [item for item in forbidden if item in text]


def reindex(world, doc_keys, embedder, *, parse=None):
    """문서를 다시 색인한다(청크 ID가 바뀐다). 대기 중인 작업을 모두 처리한다."""
    from evaluation.world import WORKER, _ensure_uploader, claim_scoped, in_process_parse

    for key in doc_keys:
        document = world.documents[key]
        org_key = next(k for k, org in world.organizations.items() if org.id == document.org_id)
        reindex_document(_ensure_uploader(world, org_key), document.id)
    while (claim := claim_scoped(WORKER, [world.documents[key].pk for key in doc_keys])) is not None:  # 다시 색인한 문서의 작업만(다른 대기 작업은 건드리지 않는다)
        process_job(claim, embedder, parse=parse or in_process_parse())
    for key in doc_keys:
        world.documents[key].refresh_from_db()


__all__ = ["CaseRun", "chunks_hold", "dump", "leaks", "reindex", "resolve_chunk_ids", "run_question", "seed_history", "squash"]
