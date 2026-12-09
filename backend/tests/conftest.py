"""시험 공통 설정."""

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def clear_throttle_counters():
    # 요청 제한(DRF throttle)은 캐시에 IP별 횟수를 쌓는다. 시험이 모두 같은 IP(127.0.0.1)라 시험마다 비운다.
    cache.clear()
    yield
    cache.clear()
