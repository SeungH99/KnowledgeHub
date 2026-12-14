"""시험 공통 설정."""

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_throttle_counters():
    # 요청 제한(DRF throttle)은 캐시에 IP별 횟수를 쌓는다. 시험이 모두 같은 IP(127.0.0.1)라 시험마다 비운다.
    cache.clear()
    yield
    cache.clear()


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
