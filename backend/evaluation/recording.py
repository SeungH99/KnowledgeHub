"""녹화 실행(이슈 18). 계획의 모든 입력을 임베더로 한 번씩 보내 벡터를 녹화 파일(`library/embeddings/recorded.py` 형식)로 쓴다.

진짜 호출은 `make_voyage_embedder()`가 만든 `VoyageEmbedder` 하나뿐이고 명령이 확인 플래그를 받은 뒤에만 부른다. 키는 설정에서만 읽고 어디에도 쓰거나 출력하지 않는다.
"""

import datetime

from django.conf import settings

from library.embeddings import recorded
from library.embeddings.voyage import VoyageEmbedder


def make_voyage_embedder():
    """설정의 키·엔드포인트·모델로 Voyage 클라이언트를 만든다. 키가 없으면 ValueError(키 값은 담지 않는다)."""
    if not settings.VOYAGE_API_KEY:
        raise ValueError("VOYAGE_API_KEY가 비어 있습니다.")
    return VoyageEmbedder(
        api_key=settings.VOYAGE_API_KEY,
        endpoint=settings.EMBEDDING_ENDPOINT,
        model=settings.EMBEDDING_MODEL,
        timeout=settings.EMBEDDING_REQUEST_TIMEOUT_SECONDS,
        max_retries=settings.EMBEDDING_MAX_RETRIES,
        batch_max_texts=settings.EMBEDDING_BATCH_MAX_TEXTS,
        batch_max_chars=settings.EMBEDDING_BATCH_MAX_CHARS,
        text_max_chars=settings.EMBEDDING_TEXT_MAX_CHARS,
    )


def _embed_queries(embedder, texts):
    batch = getattr(embedder, "embed_queries", None)
    return batch(texts) if batch is not None else [embedder.embed_query(text) for text in texts]


def record(plan, embedder, output, *, dtype="f32", recorded_at=None):
    """계획의 문서·질의 입력을 모두 임베딩해 output에 쓴다. 요약 {model, count, path, dtype}를 돌려준다."""
    documents = embedder.embed_documents(plan.documents)
    queries = _embed_queries(embedder, plan.queries)
    entries = [("document", text, vector) for text, vector in zip(plan.documents, documents, strict=True)]
    entries += [("query", text, vector) for text, vector in zip(plan.queries, queries, strict=True)]
    stamp = recorded_at or datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    recorded.write_file(output, model=embedder.model_key, entries=entries, recorded_at=stamp, dtype=dtype)
    return {"model": embedder.model_key, "count": len(entries), "path": str(output), "dtype": dtype}
