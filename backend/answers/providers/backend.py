"""생성 백엔드 고르기(`KH_GENERATION_BACKEND`): fake(시험, CI, 키 없는 fixture 모드) 또는 anthropic(`ANTHROPIC_API_KEY` 필요). 키를 저장소에 넣지 않는다.

임베딩 백엔드(`library/embeddings/backend.py`)와 같은 방식이다. 설정이 비어 있으면 키가 있을 때만 anthropic이라 키 없는 환경은 가짜로 돈다.
anthropic을 골랐는데 키가 비어 있으면 질의 처리를 멈추지 않고 `ProviderNotConfigured`로 알린다. 파이프라인이 그 질의를 근거 전용
(`PROVIDER_NOT_CONFIGURED`, Claude 호출 없음)으로 닫는다(시스템 아키텍처 4.2 "키 미설정").
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from answers.providers.anthropic_provider import AnthropicProvider
from answers.providers.fake import FakeProvider

BACKENDS = ("fake", "anthropic")


class ProviderNotConfigured(Exception):
    """anthropic 백엔드인데 ANTHROPIC_API_KEY가 없다."""


def resolve_backend_name(configured, api_key):
    """설정이 비어 있으면 키가 있을 때만 anthropic이다(키 없이 진짜 호출을 시도하지 않는다)."""
    return configured or ("anthropic" if api_key else "fake")


_anthropic_provider = None


def get_provider():
    global _anthropic_provider
    name = settings.GENERATION_BACKEND
    if name == "fake":
        return FakeProvider(delay=settings.GENERATION_FAKE_DELAY_SECONDS)
    if name == "anthropic":
        if not settings.ANTHROPIC_API_KEY:
            raise ProviderNotConfigured()
        # SDK 클라이언트는 스레드 안전하고 연결 풀을 공유한다. 설정(키, 모델, 한도, effort 등 만들 때 쓴 값)이 바뀐 경우만 새로 만든다.
        wanted = (
            settings.ANTHROPIC_API_KEY,
            settings.GENERATION_MODEL,
            settings.GENERATION_REQUEST_TIMEOUT_SECONDS,
            settings.GENERATION_MAX_RETRIES,
            settings.GENERATION_MAX_TOKENS,
            settings.GENERATION_EFFORT,
            settings.GENERATION_RETRY_AFTER_CAP_SECONDS,
        )
        if _anthropic_provider is None or _anthropic_provider[0] != wanted:
            provider = AnthropicProvider(
                api_key=settings.ANTHROPIC_API_KEY,
                model=settings.GENERATION_MODEL,
                timeout=settings.GENERATION_REQUEST_TIMEOUT_SECONDS,
                max_retries=settings.GENERATION_MAX_RETRIES,
                max_tokens=settings.GENERATION_MAX_TOKENS,
                effort=settings.GENERATION_EFFORT,
                retry_after_cap_seconds=settings.GENERATION_RETRY_AFTER_CAP_SECONDS,
            )
            _anthropic_provider = (wanted, provider)
        return _anthropic_provider[1]
    raise ImproperlyConfigured(f"KH_GENERATION_BACKEND는 {' 또는 '.join(BACKENDS)}여야 합니다: {name!r}")
