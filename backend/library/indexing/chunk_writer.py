"""청크·ChunkBlock·ChunkEmbedding 쓰기(시스템 아키텍처 5.3). 한 트랜잭션이고 이 작업의 `index_job_id`가 아직 활성 포인터가 아니므로 검색에 보이지 않는다.

이 작업 행을 `lease_token`이 같을 때만 FOR UPDATE로 잠근다(Document는 잠그지 않는다. 잠금 순서는 Document -> IndexJob이고 여기서는 IndexJob 하나만 잡는다).
임대를 잃은 워커가 다른 워커의 청크 세트와 겹쳐 쓰지 못한다. 같은 작업을 이어받은 워커는 앞 시도가 커밋하고 간 청크를 먼저 지우고 다시 쓴다
(`chunk_job_ordinal_uniq`가 같은 순번을 두 번 받지 않는다). 임베딩 계산은 이 트랜잭션 밖이다(호출하는 쪽이 벡터를 가져온다).
"""

from django.db import transaction

from library.documents.models import Chunk, ChunkBlock, ChunkEmbedding, IndexJob, JobStatus
from library.indexing.errors import LeaseLost


def lock_leased_job(claim):
    """임대를 쥔 작업 행을 잠가 돌려준다. 토큰이 다르거나 RUNNING이 아니면 LeaseLost다. 트랜잭션 안에서만 부른다."""
    job = IndexJob.objects.select_for_update().filter(pk=claim.job_id, lease_token=claim.token, status=JobStatus.RUNNING).first()
    if job is None:
        raise LeaseLost(str(claim.job_id))
    return job


@transaction.atomic
def write_chunks(claim, chunks, vectors, *, model_key, parser_version, chunk_spec):
    """청크 목록과 같은 순서의 벡터 목록을 쓰고 쓴 청크 수를 돌려준다. 이 작업이 앞서 남긴 청크는 먼저 지운다."""
    job = lock_leased_job(claim)
    # 앞 시도가 남긴 청크가 있을 때만 지운다. 새 작업은 지울 것이 없고, 지우는 문장(하위 질의가 낀 DELETE)은 표가 크면 느리다(색인 작업마다 한 번씩 물었다).
    if Chunk.objects.filter(index_job_id=job.id).exists():
        ChunkEmbedding.objects.filter(chunk__index_job_id=job.id).delete()
        ChunkBlock.objects.filter(chunk__index_job_id=job.id).delete()
        Chunk.objects.filter(index_job_id=job.id).delete()

    rows = [
        Chunk(org_id=job.org_id, document_id=job.document_id, version_id=job.version_id, index_job_id=job.id, ordinal=chunk.ordinal, text=chunk.text)
        for chunk in chunks
    ]
    Chunk.objects.bulk_create(rows)
    ChunkBlock.objects.bulk_create(
        ChunkBlock(org_id=job.org_id, chunk=row, block_index=index, text=block.text, locator=block.locator)
        for row, chunk in zip(rows, chunks, strict=True)
        for index, block in enumerate(chunk.blocks)
    )
    ChunkEmbedding.objects.bulk_create(
        ChunkEmbedding(org_id=job.org_id, chunk=row, model_key=model_key, embedding=vector)
        for row, vector in zip(rows, vectors, strict=True)
    )
    IndexJob.objects.filter(pk=job.id).update(parser_version=parser_version, chunk_spec=chunk_spec, embedding_model=model_key)
    return len(rows)
