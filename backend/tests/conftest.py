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
