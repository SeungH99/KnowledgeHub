"""키워드 갈래 진단(이슈 43): 질의별 낱말, 낱말마다 걸리는 청크 수, 정답 청크의 키워드·벡터·RRF 순위를 보여 주는 측정 도구."""

import pytest

from evaluation import dataset, keyword_diagnosis, retrieval
from library.embeddings.fake import FakeEmbedder
from search import hybrid
from tests.evaluation_helpers import module_world, world  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module")
def data():
    return dataset.load()


def test_each_answerable_case_gets_its_words_their_chunk_counts_and_the_expected_chunk_ranks(world, data):
    rows = keyword_diagnosis.diagnose(world, data, FakeEmbedder())

    answerable = [case for case in data.cases if case.category == "answerable"]
    assert [row["id"] for row in rows] == [case.id for case in answerable]
    for case, row in zip(answerable, rows):
        assert row["words"] == hybrid.keywords(case.question)
        assert list(row["word_counts"]) == row["words"]
        assert all(count >= 0 for count in row["word_counts"].values())
        assert {"keyword_hits", "keyword_rank", "vector_rank", "rrf_rank", "matched_words", "ahead_matched_counts"} <= set(row)


def test_the_rrf_rank_agrees_with_the_evaluation_rank_inside_the_result_limit(world, data):
    rows = {row["id"]: row for row in keyword_diagnosis.diagnose(world, data, FakeEmbedder())}
    report = retrieval.evaluate(world, data, FakeEmbedder(), retrieval.SearchConfig.current())

    for case_row in report["cases"]:
        if case_row["category"] == "answerable" and case_row["rank"] is not None:
            assert rows[case_row["id"]]["rrf_rank"] == case_row["rank"]


def test_the_matched_words_are_the_query_words_found_in_the_expected_chunk_text(world, data):
    rows = keyword_diagnosis.diagnose(world, data, FakeEmbedder())

    for row in rows:
        assert set(row["matched_words"]) <= set(row["words"])
        if row["keyword_rank"] is not None:
            assert row["matched_words"]  # 키워드 갈래에 든 청크는 적어도 한 낱말을 가졌다
            assert len(row["ahead_matched_counts"]) == row["keyword_rank"] - 1
            assert all(count >= len(row["matched_words"]) for count in row["ahead_matched_counts"])


def test_the_markdown_table_has_one_line_per_case_and_shows_missing_ranks_as_a_dash():
    rows = [
        {"id": "A01", "words": ["구매"], "word_counts": {"구매": 3}, "keyword_hits": 3, "keyword_rank": 1, "vector_rank": None, "rrf_rank": 2, "matched_words": ["구매"], "ahead_matched_counts": []},
    ]

    table = keyword_diagnosis.markdown_table(rows)

    assert "| A01 |" in table and "구매:3" in table
    assert "| 1 | - | 2 |" in table
