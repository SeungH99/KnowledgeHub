"""청크 쓰기(시스템 아키텍처 5.3 "청크·ChunkBlock·ChunkEmbedding 쓰기", 활성 포인터가 아니므로 검색에 보이지 않는다)."""

import uuid

import pytest

from library.documents.models import Chunk, ChunkBlock, ChunkEmbedding, IndexJob
from library.embeddings.fake import FakeEmbedder
from library.formats.blocks import Block
from library.formats.chunking import Chunk as ParsedChunk
from library.indexing import chunk_writer, queue
from library.indexing.errors import LeaseLost
from tests.factories import make_org
from tests.index_helpers import queued_job, requester

pytestmark = pytest.mark.django_db

EMBEDDER = FakeEmbedder()


def parsed_chunks():
    first = Block("출장비 규정", {"kind": "heading", "path": ["출장비 규정"], "para": 1}, tag="h1")
    second = Block("정산은 매월 말일까지 한다.", {"kind": "heading", "path": ["출장비 규정"], "para": 2})
    third = Block("증빙은 영수증이다.", {"kind": "heading", "path": ["출장비 규정", "증빙"], "para": 1})
    return [ParsedChunk(0, (first, second)), ParsedChunk(1, (third,))]


def write(claim, chunks=None, **overrides):
    chunks = parsed_chunks() if chunks is None else chunks
    vectors = overrides.pop("vectors", EMBEDDER.embed_documents([chunk.text for chunk in chunks]))
    return chunk_writer.write_chunks(
        claim, chunks, vectors, model_key=EMBEDDER.model_key, parser_version="kh-parse-test", chunk_spec={"max_chars": 800}, **overrides
    )


@pytest.fixture
def claim():
    org = make_org("가상조직 청크")
    queued_job(org, requester(org))
    return queue.claim_next("워커-1")


def test_chunks_blocks_and_embeddings_are_written_for_the_job(claim):
    count = write(claim)

    chunks = list(Chunk.objects.filter(index_job_id=claim.job_id).order_by("ordinal"))
    assert count == 2
    assert [(chunk.ordinal, chunk.text) for chunk in chunks] == [
        (0, "출장비 규정\n정산은 매월 말일까지 한다."),
        (1, "증빙은 영수증이다."),
    ]
    assert {(chunk.org_id, chunk.document_id, chunk.version_id) for chunk in chunks} == {(claim.org_id, claim.document_id, claim.version_id)}
    blocks = list(ChunkBlock.objects.filter(chunk=chunks[0]).order_by("block_index"))
    assert [(block.block_index, block.text, block.locator["para"]) for block in blocks] == [
        (0, "출장비 규정", 1),
        (1, "정산은 매월 말일까지 한다.", 2),
    ]
    embedding = ChunkEmbedding.objects.get(chunk=chunks[1], model_key="fake-hash-1024")
    assert list(embedding.embedding) == pytest.approx(EMBEDDER.embed_query("증빙은 영수증이다."))
    assert embedding.org_id == claim.org_id


def test_the_job_records_what_produced_the_chunks(claim):
    write(claim)

    job = IndexJob.objects.get(pk=claim.job_id)
    assert (job.parser_version, job.chunk_spec, job.embedding_model) == ("kh-parse-test", {"max_chars": 800}, "fake-hash-1024")


def test_writing_again_replaces_what_an_earlier_attempt_left(claim):
    write(claim)
    write(claim, chunks=parsed_chunks()[:1])

    assert Chunk.objects.filter(index_job_id=claim.job_id).count() == 1
    assert ChunkEmbedding.objects.filter(chunk__index_job_id=claim.job_id).count() == 1
    assert ChunkBlock.objects.filter(chunk__index_job_id=claim.job_id).count() == 2


def test_a_worker_that_lost_the_lease_writes_nothing(claim):
    stale = queue.Claim(**{**claim.__dict__, "token": uuid.uuid4()})

    with pytest.raises(LeaseLost):
        write(stale)

    assert Chunk.objects.count() == 0


def test_a_failure_in_the_middle_leaves_no_partial_set(claim):
    bad_vectors = EMBEDDER.embed_documents(["하나", "둘"])
    bad_vectors[1] = [0.5, 0.5]  # 차원이 틀린 벡터

    with pytest.raises(Exception):  # noqa: B017 (DB가 거절한다)
        write(claim, vectors=bad_vectors)

    assert Chunk.objects.count() == 0
    assert ChunkBlock.objects.count() == 0
    assert ChunkEmbedding.objects.count() == 0


def test_an_empty_document_writes_no_chunks_and_still_records_the_job(claim):
    assert write(claim, chunks=[], vectors=[]) == 0
    assert Chunk.objects.count() == 0


def test_a_first_write_for_a_job_issues_no_delete_statements(claim):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as queries:
        write(claim)

    assert not [q["sql"] for q in queries if q["sql"].lstrip().upper().startswith("DELETE")]


def test_a_retry_after_a_partial_attempt_still_clears_the_earlier_rows(claim):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    write(claim)
    first_ids = set(Chunk.objects.filter(index_job_id=claim.job_id).values_list("id", flat=True))

    with CaptureQueriesContext(connection) as queries:
        write(claim)

    assert [q for q in queries if q["sql"].lstrip().upper().startswith("DELETE")]
    assert not first_ids & set(Chunk.objects.filter(index_job_id=claim.job_id).values_list("id", flat=True))
    assert Chunk.objects.filter(index_job_id=claim.job_id).count() == 2
