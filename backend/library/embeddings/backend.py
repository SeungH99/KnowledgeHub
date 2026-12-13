"""임베딩 백엔드 고르기(`KH_EMBEDDING_BACKEND`): fake(시험, 로컬 기본), voyage(`VOYAGE_API_KEY` 필요), recorded(저장소의 녹화 벡터 재생, 이슈 18의 CI 관문). 키를 저장소에 넣지 않는다."""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from library.embeddings.fake import FakeEmbedder
from library.embeddings.recorded import RecordedEmbedder, RecordedFileError
from library.embeddings.voyage import VoyageEmbedder

BACKENDS = ("fake", "voyage", "recorded")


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
    if name == "recorded":
        # 파일이 없으면 가짜로 물러서지 않고 멈춘다(관문이 거짓이 되지 않게). 파일은 record_embeddings 명령이 만든다.
        try:
            return RecordedEmbedder.load(settings.EMBEDDING_RECORDED_FILE)
        except RecordedFileError as error:
            raise ImproperlyConfigured(f"KH_EMBEDDING_BACKEND=recorded: {error} (re-record: python manage.py record_embeddings)") from error
    raise ImproperlyConfigured(f"KH_EMBEDDING_BACKEND는 {' 또는 '.join(BACKENDS)}여야 합니다: {name!r}")
