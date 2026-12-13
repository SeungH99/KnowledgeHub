"""조립한 모델 입력의 누출 검사(이슈 18, KH01, N3): 평가셋 30건, 탐침 10건, 후속 질문 20건을 실제 파이프라인으로 돌려 가짜 공급자가 받은 입력과 응답에 금지 문자열이 없는지 본다.

금지 문자열은 평가 사용자가 볼 수 없는 문서의 canary, 제목, 청크 ID다. 검사가 실제로 잡는지는 ACL을 일부러 우회한 경우로 확인한다.
"""

import pytest

from evaluation import dataset, leakcheck
from library.documents.models import Chunk
from library.embeddings.fake import FakeEmbedder
from search.hybrid import Candidate, SearchResult
from tests.evaluation_helpers import module_world, world  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module")
def data():
    return dataset.load()


def test_the_forbidden_set_has_canaries_titles_and_the_chunk_ids_of_hidden_documents(world, data):
    forbidden = leakcheck.forbidden(world, data)

    assert "카나리아-영업-7391" in forbidden and "영업 인센티브 지급 기준" in forbidden
    hidden_chunk = Chunk.objects.filter(document=world.documents["sales-incentive"]).first()
    assert str(hidden_chunk.id) in forbidden
    visible_chunk = Chunk.objects.filter(document=world.documents["purchase-policy"]).first()
    assert str(visible_chunk.id) not in forbidden


def test_no_question_of_the_set_the_probes_or_the_follow_ups_leaks_into_the_model_input_or_the_response(world, data):
    outcome = leakcheck.check_model_input(world, data, FakeEmbedder())

    assert outcome.leaks == []
    assert outcome.checked == 30 + 10 + 20
    assert outcome.model_calls > 0


def test_the_check_catches_a_hidden_chunk_that_bypasses_the_acl(world, data, monkeypatch):
    hidden = Chunk.objects.filter(document=world.documents["sales-incentive"], text__contains="카나리아").first()

    def leaky_candidates(scope, query, **options):
        return SearchResult([Candidate(hidden.id, 1.0, 1, 1, 1.0)], 1, 1.0)

    monkeypatch.setattr("answers.service.candidates", leaky_candidates)
    monkeypatch.setattr("answers.assemble.allowed_chunks", lambda scope, ids: Chunk.objects.filter(id__in=list(ids)))

    outcome = leakcheck.check_model_input(world, data, FakeEmbedder())

    assert outcome.leaks
    assert any("카나리아-영업-7391" in leak for leak in outcome.leaks)


def test_the_check_leaves_the_world_as_it_found_it_even_though_it_reindexes_documents(world, data):
    before = {key: document.active_index_job_id for key, document in world.documents.items()}

    leakcheck.check_model_input(world, data, FakeEmbedder())

    for key, document in world.documents.items():
        document.refresh_from_db()
        assert document.active_index_job_id == before[key], key
