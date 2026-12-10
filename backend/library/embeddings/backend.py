"""임베딩 백엔드 고르기(`KH_EMBEDDING_BACKEND`): fake(시험, CI, 로컬 기본) 또는 voyage(`VOYAGE_API_KEY` 필요). 키를 저장소에 넣지 않는다."""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from library.embeddings.fake import FakeEmbedder
from library.embeddings.voyage import VoyageEmbedder

BACKENDS = ("fake", "voyage")


def resolve_backend_name(configured, api_key):
    """설정이 비어 있으면 키가 있을 때만 voyage다(키 없이 진짜 호출을 시도하지 않는다)."""
    return configured or ("voyage" if api_key else "fake")


def get_embedder():
    name = settings.EMBEDDING_BACKEND
    if name == "fake":
        return FakeEmbedder()
    if name == "voyage":
        if not settings.VOYAGE_API_KEY:
            raise ImproperlyConfigured("KH_EMBEDDING_BACKEND=voyage에는 VOYAGE_API_KEY가 필요합니다.")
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
    raise ImproperlyConfigured(f"KH_EMBEDDING_BACKEND는 {' 또는 '.join(BACKENDS)}여야 합니다: {name!r}")
