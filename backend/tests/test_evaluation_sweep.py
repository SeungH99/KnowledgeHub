"""설정 비교 도구(이슈 18, OPEN-15·18): τ 곡선, 청크 크기·후보 수·RRF 상수 격자. 값을 고르지 않고 비교 표와 제안만 낸다."""

import pytest

from evaluation import dataset, sweep, world as world_module
from library.embeddings.fake import FakeEmbedder


def answerable(case_id, keyword_hits, top_similarity):
    return {"id": case_id, "category": "answerable", "keyword_hits": keyword_hits, "top_similarity": top_similarity}


def withheld(case_id, keyword_hits, top_similarity, category="no_evidence"):
    return {"id": case_id, "category": category, "keyword_hits": keyword_hits, "top_similarity": top_similarity}


ROWS = [
    answerable("A1", 3, 0.55),  # 키워드 적중은 판정에 쓰지 않는다(이슈 42). 유사도만 본다
    answerable("A2", 0, 0.62),
    answerable("A3", 0, 0.71),
    withheld("N1", 0, 0.40),
    withheld("N2", 0, 0.58),
    withheld("N3", 2, 0.30),  # 키워드가 우연히 맞아도 유사도가 낮으면 막힌다
    withheld("O1", 0, 0.66, "out_of_permission"),
]


def test_the_curve_counts_answerable_kept_and_withheld_blocked_for_each_tau_ignoring_keyword_hits():
    curve = sweep.tau_curve(ROWS, [0.0, 0.5, 0.6, 0.65, 0.8])

    by_tau = {point["tau"]: point for point in curve}
    assert (by_tau[0.0]["answerable_kept"], by_tau[0.0]["withheld_blocked"]) == (3, 0)
    assert (by_tau[0.5]["answerable_kept"], by_tau[0.5]["withheld_blocked"]) == (3, 2)  # N1 0.40, N3 0.30(키워드 적중이 있어도)
    assert (by_tau[0.6]["answerable_kept"], by_tau[0.6]["withheld_blocked"]) == (2, 3)  # A1(0.55)을 잃고, N2 0.58도 막힌다
    assert (by_tau[0.65]["answerable_kept"], by_tau[0.65]["withheld_blocked"]) == (1, 3)  # O1 0.66은 통과
    assert by_tau[0.8]["answerable_kept"] == 0


def test_the_proposal_is_the_largest_tau_that_keeps_every_answerable_query():
    proposal = sweep.tau_proposal(ROWS, step=0.01)

    assert proposal["tau_max"] == pytest.approx(0.55)
    assert proposal["answerable_kept"] == 3
    assert proposal["withheld_blocked"] == 2  # N1 0.40, N3 0.30
    assert proposal["withheld_total"] == 4
    assert proposal["not_blocked_at_tau"] == ["N2", "O1"]  # τ 이상이라 이 τ로는 못 막는 보류(권한 밖은 ACL이 막는다)


def test_the_over_fitting_note_names_the_gap_to_the_nearest_withheld_similarity_and_the_sample_size():
    proposal = sweep.tau_proposal(ROWS, step=0.01)

    note = proposal["overfit"]
    assert note["withheld_sample"] == 4 and note["answerable_sample"] == 3
    assert note["margin_to_lowest_answerable"] == pytest.approx(0.0)  # τ가 가장 낮은 정답의 유사도에 닿아 있다
    assert note["highest_blocked_withheld"] == pytest.approx(0.40)
    assert "표본" in note["text"]


def test_a_query_without_candidates_cannot_be_kept_by_any_tau():
    curve = sweep.tau_curve([answerable("A1", 0, None)], [0.0, 0.1])

    assert [point["answerable_kept"] for point in curve] == [0, 0]


@pytest.mark.django_db
def test_a_small_grid_runs_on_the_real_path_and_lists_every_setting_with_its_recall():
    data = dataset.load()

    result = sweep.run_sweep(
        data, FakeEmbedder(), sizes=(400,), limits=((20, 20), (30, 30)), rrf_ks=(60,), build=lambda embedder, size: world_module.build_world(embedder, max_chars=size)
    )

    assert [(r["config"]["chunk_max_chars"], r["config"]["keyword_limit"], r["config"]["rrf_k"]) for r in result["runs"]] == [(400, 20, 60), (400, 30, 60)]
    assert all(0 <= r["summary"]["recall_at_5"] <= 1 for r in result["runs"])
    assert result["vector_only"]["400"]["recall_at_5"] <= 1
    assert result["tau"]["400"]["tau_max"] is not None
    table = sweep.markdown_table(result)
    assert "chunk" in table and "400" in table and "참고" in table
    assert result["leaks"] == 0
