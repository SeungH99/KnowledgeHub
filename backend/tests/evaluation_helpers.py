"""평가 시험 도우미(이슈 18): 모듈마다 평가 세계를 한 번만 만든다. 시험 하나가 바꾼 것은 그 시험의 트랜잭션과 함께 되돌아간다.

`module_world`는 핵심 문서 27건(평가셋의 정답과 권한 밖 문서가 모두 있다)만 올린 가벼운 세계다(방해 문서 59건까지 86건을 올리면 모듈마다 몇 배 느리다).
방해 문서가 필요한 시험(청크 크기 비교, 코퍼스 전체의 ACL 일치)은 `full_world`나 직접 `build_world`를 쓴다.
"""

import pytest
from django.db import transaction
from django.test.utils import override_settings

from evaluation import corpus, world as world_module
from library.embeddings.fake import FakeEmbedder


def _build(django_db_blocker, tmp_path_factory, keys):
    root = tmp_path_factory.mktemp("originals")
    with django_db_blocker.unblock():
        outer = transaction.atomic()
        outer.__enter__()
        try:
            with override_settings(ORIGINAL_STORAGE_ROOT=str(root)):
                built = world_module.build_world(FakeEmbedder(), keys=keys)
            yield built, root
        finally:
            transaction.set_rollback(True)
            outer.__exit__(None, None, None)


@pytest.fixture(scope="module")
def module_world(django_db_setup, django_db_blocker, tmp_path_factory):
    """(세계, 원본 저장소 경로). 원본은 이 모듈의 임시 디렉터리에 쓴다(실제 볼륨을 건드리지 않는다)."""
    yield from _build(django_db_blocker, tmp_path_factory, corpus.core_keys())


@pytest.fixture(scope="module")
def module_full_world(django_db_setup, django_db_blocker, tmp_path_factory):
    yield from _build(django_db_blocker, tmp_path_factory, None)


def _prepare(built_and_root, settings):
    built, root = built_and_root
    settings.ORIGINAL_STORAGE_ROOT = str(root)
    for document in built.documents.values():
        document.refresh_from_db()
    return built


@pytest.fixture
def world(module_world, settings):
    """시험마다 문서 행을 DB에서 다시 읽고 원본 저장소를 이 모듈의 것으로 맞춘다(앞선 시험의 재색인이 파이썬 객체에 남기지 않게)."""
    return _prepare(module_world, settings)


@pytest.fixture
def full_world(module_full_world, settings):
    return _prepare(module_full_world, settings)
