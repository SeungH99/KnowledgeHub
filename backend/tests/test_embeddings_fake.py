"""가짜 임베딩 클라이언트(시험·CI·로컬 기본). 네트워크 없이 같은 글에 늘 같은 벡터를 준다."""

import math

import pytest

from library import embeddings
from library.embeddings.fake import FakeEmbedder


def dot(first, second):
    return sum(a * b for a, b in zip(first, second))


@pytest.fixture
def embedder():
    return FakeEmbedder()


def test_vectors_have_the_stored_dimension_and_unit_length(embedder):
    (vector,) = embedder.embed_documents(["구매 승인 절차는 팀장 승인 후 처리된다."])

    assert len(vector) == embeddings.DIMENSIONS
    assert math.isclose(dot(vector, vector), 1.0, rel_tol=1e-9)


def test_the_same_text_always_gives_the_same_vector(embedder):
    first = embedder.embed_documents(["출장비 정산"])[0]
    second = FakeEmbedder().embed_documents(["출장비 정산"])[0]

    assert first == second


def test_texts_that_share_words_are_closer_than_unrelated_ones(embedder):
    base, related, unrelated = embedder.embed_documents(
        ["출장비 정산 기한은 매월 말일이다", "출장비 정산 서류를 제출한다", "휴가 신청은 전산으로 한다"]
    )

    assert dot(base, related) > dot(base, unrelated)


def test_a_query_lands_in_the_same_space_as_documents(embedder):
    (document,) = embedder.embed_documents(["출장비 정산"])

    assert embedder.embed_query("출장비 정산") == document


def test_documents_come_back_in_input_order(embedder):
    vectors = embedder.embed_documents(["가", "나", "다"])

    assert vectors == [embedder.embed_query("가"), embedder.embed_query("나"), embedder.embed_query("다")]


def test_model_key_names_the_fake_so_it_never_mixes_with_a_real_model(embedder):
    assert embedder.model_key == "fake-hash-1024"
