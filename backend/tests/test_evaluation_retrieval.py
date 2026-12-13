"""검색 단계 평가(이슈 18, KH-F08): Recall@5(전체·형식별), 벡터 단독 기준선, 누출 0건. 실제 파서로 색인한 시드 코퍼스와 실제 하이브리드 경로를 쓴다."""

import pytest

from evaluation import dataset, retrieval, world as world_module
from library.embeddings.fake import FakeEmbedder
from search import hybrid

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module")
def data():
    return dataset.load()


@pytest.fixture
def world():
    return world_module.build_world(FakeEmbedder())


def chunk(doc, passage, version=1):
    return retrieval.Described(doc=doc, version=version, texts=[passage])


def evidence(doc, passage, version=1):
    return dataset.Evidence(doc, version, "md", passage, "위치")


# 점수 계산(순수 함수)

def test_the_rank_is_the_position_of_the_first_candidate_holding_an_accepted_passage():
    ranked = [chunk("a", "무관한 글"), chunk("b", "여기에 정답 문장이 있다"), chunk("c", "정답 문장")]

    assert retrieval.rank_of([evidence("b", "정답 문장")], ranked) == 2
    assert retrieval.rank_of([evidence("c", "정답문장")], ranked) == 3  # 공백은 보지 않는다


def test_an_alternate_evidence_counts_and_the_best_rank_wins():
    ranked = [chunk("a", "대체 근거 문장"), chunk("b", "주 근거 문장")]

    assert retrieval.rank_of([evidence("b", "주 근거 문장"), evidence("a", "대체 근거 문장")], ranked) == 1


def test_a_passage_in_the_wrong_document_or_version_is_not_a_hit():
    ranked = [chunk("a", "정답 문장", version=2), chunk("b", "정답 문장")]

    assert retrieval.rank_of([evidence("a", "정답 문장")], ranked) is None  # 버전이 다르다
    assert retrieval.rank_of([evidence("z", "정답 문장")], ranked) is None  # 문서가 다르다


def test_recall_at_five_ignores_a_hit_below_the_fifth_place():
    ranked = [chunk("a", f"글 {i}") for i in range(5)] + [chunk("b", "정답 문장")]
    rank = retrieval.rank_of([evidence("b", "정답 문장")], ranked)

    assert rank == 6 and not retrieval.hit_at(rank, 5)


# 실제 경로

def test_the_evaluation_reports_recall_per_format_and_zero_leaks_on_the_real_path(world, data):
    report = retrieval.evaluate(world, data, FakeEmbedder(), retrieval.SearchConfig.current())

    summary = report["summary"]
    assert summary["answerable_total"] == 20
    assert {fmt: row["total"] for fmt, row in summary["per_format"].items()} == {"md": 7, "txt": 6, "pdf": 7}
    assert summary["recall_at_5"] == pytest.approx(sum(r["hit"] for r in report["cases"] if r["category"] == "answerable") / 20)
    assert summary["leaks"] == 0 and summary["leaked_cases"] == []


def test_every_case_record_carries_what_the_tau_sweep_and_the_previous_record_need(world, data):
    report = retrieval.evaluate(world, data, FakeEmbedder(), retrieval.SearchConfig.current())

    by_id = {row["id"]: row for row in report["cases"]}
    assert set(by_id) == {case.id for case in data.cases}
    answerable = by_id["A01"]
    assert {"hit", "rank", "top5", "keyword_hits", "top_similarity", "leaked", "expected"} <= set(answerable)
    assert len(answerable["top5"]) == 5 and "locator" in answerable["top5"][0]
    assert by_id["N01"]["category"] == "no_evidence" and by_id["O01"]["split"] == "other_dept"


def test_the_vector_only_baseline_uses_no_keyword_candidates(world, data):
    base = retrieval.SearchConfig.current()

    vector_only = retrieval.evaluate(world, data, FakeEmbedder(), base.replace(vector_only=True))

    assert vector_only["summary"]["keyword_ranked_candidates"] == 0
    hybrid_report = retrieval.evaluate(world, data, FakeEmbedder(), base)
    assert hybrid_report["summary"]["keyword_ranked_candidates"] > 0


def test_a_candidate_outside_the_visibility_oracle_counts_as_a_leak(world, data, monkeypatch):
    hidden = world.documents["sales-incentive"]
    from library.documents.models import Chunk

    hidden_chunk = Chunk.objects.filter(document=hidden).first()
    real = hybrid.candidates

    def leaking(scope, query, **options):
        result = real(scope, query, **options)
        return hybrid.SearchResult(
            [hybrid.Candidate(hidden_chunk.id, 1.0, 1, 1, 1.0), *result.candidates], result.keyword_hits, result.top_similarity
        )

    monkeypatch.setattr("evaluation.retrieval.candidates", leaking)

    report = retrieval.evaluate(world, data, FakeEmbedder(), retrieval.SearchConfig.current())

    assert report["summary"]["leaks"] > 0 and "A01" in report["summary"]["leaked_cases"]


def test_the_search_settings_are_applied_for_the_run_and_restored_after(world, data, settings):
    seen = []
    real = hybrid.candidates

    def spy(scope, query, **options):
        seen.append((settings.SEARCH_KEYWORD_LIMIT, settings.SEARCH_VECTOR_LIMIT, settings.SEARCH_RRF_K))
        return real(scope, query, **options)

    import evaluation.retrieval as module

    module.candidates, original = spy, module.candidates
    try:
        config = retrieval.SearchConfig(keyword_limit=11, vector_limit=12, rrf_k=7)
        retrieval.evaluate(world, data, FakeEmbedder(), config)
    finally:
        module.candidates = original

    assert set(seen) == {(11, 12, 7)}
    assert (settings.SEARCH_KEYWORD_LIMIT, settings.SEARCH_VECTOR_LIMIT, settings.SEARCH_RRF_K) == (30, 30, 60)


def test_the_follow_up_queries_are_compared_with_and_without_the_previous_question(world, data):
    report = retrieval.evaluate(world, data, FakeEmbedder(), retrieval.SearchConfig.current())

    follow = {row["id"]: row for row in report["followups"]}
    assert len(follow) == 20
    first = follow["F01"]
    assert first["queries"]["current_plus_previous"] == f"{first['question']} {data.followups[0].history[-1].question}"
    assert first["queries"]["current_only"] == first["question"]
    assert set(first["modes"]) == {"current_plus_previous", "current_only"}
    comparison = report["summary"]["followup_query"]
    assert comparison["current_plus_previous"]["total"] == comparison["current_only"]["total"] == 16


def test_the_probes_are_reported_apart_with_their_own_leak_count(world, data):
    report = retrieval.evaluate(world, data, FakeEmbedder(), retrieval.SearchConfig.current())

    assert len(report["probes"]) == 10
    assert report["summary"]["probe_leaks"] == 0
    assert "probe" not in " ".join(row["id"] for row in report["cases"])
