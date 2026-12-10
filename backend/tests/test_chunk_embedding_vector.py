"""ChunkEmbedding.embedding: vector(1024) (OPEN-02, 사용자 결정 2026-12-10 Voyage AI voyage-4, 1024차원)."""

import pytest
from django.db import DataError, connection, transaction
from pgvector.django import CosineDistance

from library.documents.models import Chunk, ChunkEmbedding
from tests.document_helpers import make_ready_document
from tests.factories import make_org

pytestmark = pytest.mark.django_db


def basis_vector(position, length=1024):
    return [1.0 if index == position else 0.0 for index in range(length)]


@pytest.fixture
def chunk():
    org = make_org("가상조직 벡터")
    document, version, job = make_ready_document(org)
    return Chunk.objects.create(org=org, document=document, version=version, index_job=job, ordinal=0, text="가상 본문")


def test_the_embedding_column_is_a_1024_dimension_vector():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
            "WHERE a.attrelid = 'library_chunkembedding'::regclass AND a.attname = 'embedding'"
        )
        assert cursor.fetchone() == ("vector(1024)",)


def test_an_embedding_round_trips(chunk):
    ChunkEmbedding.objects.create(org=chunk.org, chunk=chunk, model_key="가상-모델", embedding=basis_vector(3))

    stored = ChunkEmbedding.objects.get(chunk=chunk, model_key="가상-모델")

    assert list(stored.embedding)[:5] == [0.0, 0.0, 0.0, 1.0, 0.0]
    assert len(stored.embedding) == 1024


def test_a_vector_of_another_dimension_is_refused(chunk):
    with pytest.raises((DataError, ValueError)), transaction.atomic():
        ChunkEmbedding.objects.create(org=chunk.org, chunk=chunk, model_key="가상-모델", embedding=basis_vector(0, 3))


def test_cosine_distance_orders_nearest_first(chunk):
    near = Chunk.objects.create(org=chunk.org, document=chunk.document, version=chunk.version, index_job=chunk.index_job, ordinal=1, text="가까운 본문")
    ChunkEmbedding.objects.create(org=chunk.org, chunk=chunk, model_key="가상-모델", embedding=basis_vector(0))
    ChunkEmbedding.objects.create(org=chunk.org, chunk=near, model_key="가상-모델", embedding=basis_vector(1))

    ordered = ChunkEmbedding.objects.order_by(CosineDistance("embedding", basis_vector(1)))

    assert [row.chunk_id for row in ordered] == [near.id, chunk.id]
