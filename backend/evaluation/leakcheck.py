"""조립한 모델 입력의 누출 검사(이슈 18, KH01, N3). 평가셋 30건, 탐침 10건, 후속 질문 20건을 실제 질의 파이프라인(`answers.service`)으로 돌려 가짜 공급자가 받은 모델 입력과
응답의 모든 필드에 금지 문자열이 없는지 본다.

금지 문자열: 평가 사용자가 볼 수 없는 문서의 canary, 제목, 청크 ID. 질문과 응답 어디에도 나오면 안 된다. 평가 사용자가 볼 수 있는 문서의 제목은 금지어가 아니다.
이 검사는 가짜 공급자라 모델이 지시를 따르는지는 보지 않는다(그것은 생성 평가의 몫이다). 모델에 보낸 입력에 애초에 금지 문자열이 없다는 것을 확인한다.
"""

from dataclasses import dataclass, field

from django.db import transaction

from answers.providers.fake import FakeProvider
from evaluation import pipeline_run
from library.documents.models import Chunk


class _Rollback(Exception):
    pass


@dataclass
class Outcome:
    checked: int = 0
    model_calls: int = 0
    leaks: list = field(default_factory=list)  # "질의 ID: 금지 문자열"


def forbidden(world, data):
    """금지 문자열 집합: 볼 수 없는 문서의 canary·제목(데이터셋)과 그 문서들의 청크 ID."""
    visible = data.visible_keys()
    hidden_ids = [document.id for key, document in world.documents.items() if key not in visible]
    chunk_ids = {str(chunk_id) for chunk_id in Chunk.objects.filter(document_id__in=hidden_ids).values_list("id", flat=True)}
    return set(data.forbidden_strings()) | chunk_ids


def _record(outcome, label, run, banned):
    outcome.checked += 1
    outcome.model_calls += len(run.requests)
    outcome.leaks += [f"{label}: {item}" for item in pipeline_run.leaks(run, banned)]


def check_model_input(world, data, embedder):
    """모든 질의를 FakeProvider로 돌려 누출을 모은다. 재색인이 필요한 후속 질문은 저장점 안에서 하고 되돌린다."""
    banned = forbidden(world, data)
    outcome = Outcome()
    for case in data.cases:
        run = pipeline_run.run_question(world, data.eval_username, case.question, FakeProvider(), embedder=embedder)
        _record(outcome, case.id, run, banned)
    for probe in data.probes:
        run = pipeline_run.run_question(world, data.eval_username, probe.question, FakeProvider(), embedder=embedder)
        _record(outcome, probe.id, run, banned)
    for follow in data.followups:
        try:
            with transaction.atomic():
                if follow.reindex:
                    pipeline_run.reindex(world, follow.reindex, embedder)
                conversation = pipeline_run.seed_history(world, data.eval_username, follow.history)
                run = pipeline_run.run_question(world, data.eval_username, follow.question, FakeProvider(), conversation=conversation, embedder=embedder)
                _record(outcome, follow.id, run, banned)
                if follow.reindex:
                    raise _Rollback  # 재색인은 되돌린다(다음 질의가 같은 세계를 본다)
        except _Rollback:
            for key in follow.reindex:
                world.documents[key].refresh_from_db()
    return outcome
