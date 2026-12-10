"""임베딩 백엔드 고르기: KH_EMBEDDING_BACKEND(fake | voyage), 키가 있으면 voyage가 기본."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from library.embeddings import backend
from library.embeddings.fake import FakeEmbedder
from library.embeddings.voyage import VoyageEmbedder


def test_the_fake_backend_needs_no_key(settings):
    settings.EMBEDDING_BACKEND = "fake"

    assert isinstance(backend.get_embedder(), FakeEmbedder)


def test_the_voyage_backend_reads_its_key_and_model_from_settings(settings):
    settings.EMBEDDING_BACKEND = "voyage"
    settings.VOYAGE_API_KEY = "test-key-not-a-secret"
    settings.EMBEDDING_ENDPOINT = "https://embeddings.example.test/v1/embeddings"

    embedder = backend.get_embedder()

    assert isinstance(embedder, VoyageEmbedder)
    assert embedder.model_key == "voyage-4"


def test_voyage_without_a_key_refuses_to_start(settings):
    settings.EMBEDDING_BACKEND = "voyage"
    settings.VOYAGE_API_KEY = ""

    with pytest.raises(ImproperlyConfigured):
        backend.get_embedder()


def test_an_unknown_backend_refuses_to_start(settings):
    settings.EMBEDDING_BACKEND = "other"

    with pytest.raises(ImproperlyConfigured):
        backend.get_embedder()


@pytest.mark.parametrize(
    ("backend_name", "key", "expected"),
    [("", "", "fake"), ("", "key-value", "voyage"), ("fake", "key-value", "fake"), ("voyage", "", "voyage")],
)
def test_the_default_backend_is_voyage_only_when_a_key_is_present(backend_name, key, expected):
    assert backend.resolve_backend_name(backend_name, key) == expected
