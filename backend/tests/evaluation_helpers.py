"""평가 시험 도우미(이슈 18): 모듈마다 평가 세계를 한 번만 만든다(문서 86건을 올리는 데 시간이 걸린다). 시험 하나가 바꾼 것은 그 시험의 트랜잭션과 함께 되돌아간다."""

import pytest
from django.db import transaction
from django.test.utils import override_settings

from evaluation import world as world_module
from library.embeddings.fake import FakeEmbedder


@pytest.fixture(scope="module")
def module_world(django_db_setup, django_db_blocker, tmp_path_factory):
    """(세계, 원본 저장소 경로). 원본은 이 모듈의 임시 디렉터리에 쓴다(실제 볼륨을 건드리지 않는다)."""
    root = tmp_path_factory.mktemp("originals")
    with django_db_blocker.unblock():
        outer = transaction.atomic()
        outer.__enter__()
        try:
            with override_settings(ORIGINAL_STORAGE_ROOT=str(root)):
                built = world_module.build_world(FakeEmbedder())
            yield built, root
        finally:
            transaction.set_rollback(True)
            outer.__exit__(None, None, None)


@pytest.fixture
def world(module_world, settings):
    """시험마다 문서 행을 DB에서 다시 읽고 원본 저장소를 이 모듈의 것으로 맞춘다(앞선 시험의 재색인이 파이썬 객체에 남기지 않게)."""
    built, root = module_world
    settings.ORIGINAL_STORAGE_ROOT = str(root)
    for document in built.documents.values():
        document.refresh_from_db()
    return built
