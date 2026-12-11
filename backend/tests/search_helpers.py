"""검색·열람 시험 도우미. 활성 색인이 있는 문서와 청크를 서비스 없이 직접 만든다. 이름과 본문은 모두 가상이다."""

import itertools

from django.utils import timezone

from library.documents.models import Chunk, ChunkBlock, ChunkEmbedding, Document
from library.embeddings.fake import FakeEmbedder
from tests.document_helpers import make_document, make_job, make_ready_document, make_version

_counter = itertools.count(1)
EMBEDDER = FakeEmbedder()


def heading_locator(title="가상 규정", para=1):
    return {"kind": "heading", "path": [title], "para": para}


def add_chunk(document, version, job, text, *, ordinal=0, locator=None, embed=True):
    """청크 하나(블록 하나, 가짜 임베딩)를 이 색인 작업 아래 만든다."""
    chunk = Chunk.objects.create(org=document.org, document=document, version=version, index_job=job, ordinal=ordinal, text=text)
    ChunkBlock.objects.create(org=document.org, chunk=chunk, block_index=0, text=text, locator=locator or heading_locator(para=ordinal + 1))
    if embed:
        ChunkEmbedding.objects.create(org=document.org, chunk=chunk, model_key=EMBEDDER.model_key, embedding=EMBEDDER.embed_query(text))
    return chunk


def make_indexed_document(org, folder=None, user=None, *, text=None, texts=None, **extra):
    """활성 색인이 있는 READY 문서와 그 청크 목록. 돌려주는 값은 (문서, 버전, 작업, 청크 목록)이다."""
    document, version, job = make_ready_document(org, folder, user, **extra)
    texts = texts if texts is not None else [text or f"가상 본문 {next(_counter)}"]
    chunks = [add_chunk(document, version, job, body, ordinal=index) for index, body in enumerate(texts)]
    return document, version, job, chunks


def make_state_document(org, state, folder=None, user=None, **extra):
    """문서 상태 하나를 만든다. 상태: DRAFT, UPLOAD_PENDING, READY(활성 색인 있음), READY_NO_ACTIVE(READY인데 활성 색인 없음), DELETED.

    READY 계열은 청크도 하나 가진다(READY_NO_ACTIVE의 청크는 아직 활성이 아닌 작업의 것이다). 돌려주는 값은 (문서, 청크 또는 None)이다.
    """
    if state in ("DRAFT", "UPLOAD_PENDING"):
        return make_document(org, folder, user, lifecycle=state, **extra), None
    if state == "READY_NO_ACTIVE":
        document = make_document(org, folder, user, lifecycle="READY", **extra)
        version = make_version(document, status="INDEXING")
        job = make_job(version, status="RUNNING")
        Document.objects.filter(pk=document.pk).update(target_index_job_id=job.id)
        document.refresh_from_db()
        return document, add_chunk(document, version, job, f"아직 활성이 아닌 본문 {next(_counter)}")
    document, version, job, chunks = make_indexed_document(org, folder, user, **extra)
    if state == "DELETED":
        Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())
        document.refresh_from_db()
    return document, chunks[0]
