"""시험 공통 설정."""

import threading

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_throttle_counters():
    # 요청 제한(DRF throttle)은 캐시에 IP별 횟수를 쌓는다. 시험이 모두 같은 IP(127.0.0.1)라 시험마다 비운다.
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def use_fast_password_hasher(settings):
    # Django 기본 PBKDF2는 100만 회라 해시 한 번에 약 0.2초다(시험 한 번에 사용자 만들기와 로그인으로 수차례). 시험 실행에서만 빠른 해시를 쓴다(Django 문서 "Speeding up the tests > Password hashing").
    # pytest 실행 밖에는 영향이 없다. 운영 설정은 Django 기본 해시 그대로이고 tests/test_password_hashers.py가 지킨다.
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def query_threads_finish_before_the_database_is_flushed():
    # 질의 처리 스레드(answers/stream.py, 이름 kh-query)는 응답 스트림을 끝까지 읽지 않아도 혼자 DB를 쓴다(연결이 끊겨도 끝까지 저장하는 것이 제품 동작이다).
    # 시험이 스트림을 읽지 않고 끝나면 스레드가 시험보다 오래 살아, 시험 끝의 테이블 비우기(TRUNCATE)와 엉켜 교착(DeadlockDetected, 이슈 30)이 난다.
    # 이 픽스처는 pytest-django의 DB 정리보다 먼저 정리되므로 여기서 스레드가 끝나기를 기다린다. 끝나지 않으면 조용히 넘기지 않고 시험을 실패시킨다.
    yield
    stuck = []
    for thread in threading.enumerate():
        if thread.name == "kh-query":
            thread.join(timeout=30)
            if thread.is_alive():
                stuck.append(thread.ident)
    assert not stuck, f"질의 처리 스레드가 시험이 끝난 뒤에도 30초 넘게 돌고 있다: {stuck}"


@pytest.fixture(autouse=True)
def pin_enabled_formats(settings):
    # 1단계 기본(pdf, md, txt)을 가정하는 시험이 .env의 KH_ENABLED_FORMATS 값에 흔들리지 않게 시험마다 고정한다.
    # 다른 값이 필요한 시험은 시험 안에서 settings.ENABLED_FORMATS를 다시 정한다.
    settings.ENABLED_FORMATS = ["pdf", "md", "txt"]


@pytest.fixture(autouse=True)
def isolated_original_storage(settings, tmp_path):
    # 원본 저장소(내용 주소 파일)는 시험마다 빈 임시 디렉터리를 쓴다. 실제 볼륨(/data)을 건드리지 않는다.
    settings.ORIGINAL_STORAGE_ROOT = str(tmp_path / "originals")


@pytest.fixture(autouse=True)
def pin_fake_embedding_backend(settings):
    # 시험은 네트워크를 쓰지 않는다. .env의 KH_EMBEDDING_BACKEND·VOYAGE_API_KEY 값에 흔들리지 않게 가짜 백엔드로 고정한다.
    settings.EMBEDDING_BACKEND = "fake"
    # 근거 충분성 τ(0.42)는 voyage-4 기준이라 가짜 임베더에는 적용하지 않는다(config/settings.py). .env가 voyage로 띄워도 시험은 같은 값을 본다.
    # τ를 확인하는 시험은 judge(tau=...)로 직접 주거나 시험 안에서 settings.EVIDENCE_TAU를 정한다.
    settings.EVIDENCE_TAU = None


@pytest.fixture(autouse=True)
def pin_fake_generation_backend(settings):
    # 시험은 네트워크를 쓰지 않는다. .env의 KH_GENERATION_BACKEND·ANTHROPIC_API_KEY 값에 흔들리지 않게 가짜 공급자로 고정한다.
    settings.GENERATION_BACKEND = "fake"
    settings.ANTHROPIC_API_KEY = ""
    settings.GENERATION_FAKE_DELAY_SECONDS = 0.0
