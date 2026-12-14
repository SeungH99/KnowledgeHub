"""근거 충분성 판정(OPEN-15). 이전 청크, 후보 없음, 벡터 최고 유사도 대 τ 순서다. 키워드 적중은 판정에 쓰지 않는다(이슈 42)."""

import uuid

from search.hybrid import Candidate, SearchResult
from search.sufficiency import judge


def result(candidates=1, keyword_hits=0, top_similarity=None):
    items = [Candidate(uuid.uuid4(), 0.1, None, 1, top_similarity) for _ in range(candidates)]
    return SearchResult(items, keyword_hits, top_similarity)


def test_no_candidates_is_insufficient_even_with_prior_chunks_absent():
    verdict = judge(result(candidates=0), prior_allowed=0, tau=0.5)

    assert (verdict.sufficient, verdict.reason) == (False, "NO_CANDIDATES")


def test_an_allowed_prior_chunk_counts_as_evidence():
    verdict = judge(result(candidates=0), prior_allowed=1, tau=0.5)

    assert (verdict.sufficient, verdict.reason) == (True, "PRIOR_CHUNKS")


def test_a_keyword_hit_alone_is_not_evidence():
    verdict = judge(result(keyword_hits=2, top_similarity=0.1), prior_allowed=0, tau=0.5)

    assert (verdict.sufficient, verdict.reason) == (False, "BELOW_TAU")


def test_the_top_vector_similarity_must_reach_tau_whatever_the_keyword_hits():
    below = judge(result(top_similarity=0.4), prior_allowed=0, tau=0.5)
    at = judge(result(top_similarity=0.5), prior_allowed=0, tau=0.5)
    at_with_keywords = judge(result(keyword_hits=3, top_similarity=0.5), prior_allowed=0, tau=0.5)

    assert (below.sufficient, below.reason) == (False, "BELOW_TAU")
    assert (at.sufficient, at.reason) == (True, "ABOVE_TAU")
    assert (at_with_keywords.sufficient, at_with_keywords.reason) == (True, "ABOVE_TAU")


def test_a_candidate_without_a_vector_similarity_is_below_tau():
    verdict = judge(result(keyword_hits=2, top_similarity=None), prior_allowed=0, tau=0.5)

    assert (verdict.sufficient, verdict.reason) == (False, "BELOW_TAU")


def test_while_tau_is_undecided_the_vector_only_case_is_not_judged_and_passes():
    verdict = judge(result(top_similarity=0.01), prior_allowed=0)

    assert (verdict.sufficient, verdict.reason) == (True, "TAU_UNDECIDED")
