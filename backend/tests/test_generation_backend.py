"""생성 백엔드 고르기: KH_GENERATION_BACKEND(fake | anthropic), 키가 있으면 anthropic이 기본(임베딩 백엔드와 같은 방식)."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from answers.providers import backend
from answers.providers.anthropic_provider import AnthropicProvider
from answers.providers.fake import FakeProvider


def test_the_fake_backend_needs_no_key(settings):
    settings.GENERATION_BACKEND = "fake"

    assert isinstance(backend.get_provider(), FakeProvider)


def test_the_fake_backend_reads_its_delay_from_settings(settings):
    settings.GENERATION_BACKEND = "fake"
    settings.GENERATION_FAKE_DELAY_SECONDS = 1.5

    assert backend.get_provider().delay == 1.5


def test_the_anthropic_backend_reads_model_and_limits_from_settings(settings):
    settings.GENERATION_BACKEND = "anthropic"
    settings.ANTHROPIC_API_KEY = "sk-ant-test-not-real"

    provider = backend.get_provider()

    assert isinstance(provider, AnthropicProvider)
    assert provider.model == "claude-sonnet-5-5"
    assert provider.max_tokens == settings.GENERATION_MAX_TOKENS
    assert provider.client.timeout == settings.GENERATION_REQUEST_TIMEOUT_SECONDS
    assert provider.client.max_retries == settings.GENERATION_MAX_RETRIES


def test_anthropic_without_a_key_is_reported_as_not_configured(settings):
    settings.GENERATION_BACKEND = "anthropic"
    settings.ANTHROPIC_API_KEY = ""

    with pytest.raises(backend.ProviderNotConfigured):
        backend.get_provider()


def test_an_unknown_backend_refuses_to_start(settings):
    settings.GENERATION_BACKEND = "other"

    with pytest.raises(ImproperlyConfigured):
        backend.get_provider()


@pytest.mark.parametrize(
    ("backend_name", "key", "expected"),
    [("", "", "fake"), ("", "key-value", "anthropic"), ("fake", "key-value", "fake"), ("anthropic", "", "anthropic")],
)
def test_the_default_backend_is_anthropic_only_when_a_key_is_present(backend_name, key, expected):
    assert backend.resolve_backend_name(backend_name, key) == expected


def test_the_tests_run_on_the_fake_backend_whatever_the_environment_says(settings):
    # conftest가 고정한다. .env에 키가 있어도 시험은 진짜 API를 부르지 않는다.
    assert settings.GENERATION_BACKEND == "fake"


@pytest.mark.parametrize(
    "name, value, attribute",
    [
        ("GENERATION_MODEL", "claude-sonnet-5", "model"),
        ("GENERATION_MAX_TOKENS", 777, "max_tokens"),
        ("GENERATION_EFFORT", "low", "effort"),
    ],
)
def test_the_cached_anthropic_provider_follows_every_setting_it_was_built_from(settings, name, value, attribute):
    settings.GENERATION_BACKEND = "anthropic"
    settings.ANTHROPIC_API_KEY = "sk-ant-test-not-real"
    before = backend.get_provider()

    setattr(settings, name, value)
    after = backend.get_provider()

    assert getattr(after, attribute) == value and after is not before


def test_the_cached_anthropic_provider_is_rebuilt_when_the_retry_after_cap_changes(settings):
    settings.GENERATION_BACKEND = "anthropic"
    settings.ANTHROPIC_API_KEY = "sk-ant-test-not-real"
    before = backend.get_provider()

    settings.GENERATION_RETRY_AFTER_CAP_SECONDS = settings.GENERATION_RETRY_AFTER_CAP_SECONDS + 5

    assert backend.get_provider() is not before


def test_the_same_settings_reuse_one_provider_and_its_connection_pool(settings):
    settings.GENERATION_BACKEND = "anthropic"
    settings.ANTHROPIC_API_KEY = "sk-ant-test-not-real"

    assert backend.get_provider() is backend.get_provider()
