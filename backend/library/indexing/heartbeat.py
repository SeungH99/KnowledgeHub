"""처리 중 임대 연장(시스템 아키텍처 5.3). 파싱 대기 루프와 임베딩 배치 사이에서 `beat()`를 부른다. 연장 주기(INDEX_LEASE_RENEW_SECONDS)가 지났을 때만
DB를 건드린다. 연장이 거절되면(다른 워커가 이어받았거나 작업이 닫힘) LeaseLost를 던져 처리를 멈춘다.
종료 요청(should_stop)은 부를 때마다 본다. 서 있으면 ShutdownRequested를 던져 처리를 멈추고 작업은 큐로 돌아간다(리뷰 지적 8)."""

import time

from django.conf import settings

from library.indexing import queue
from library.indexing.errors import LeaseLost, ShutdownRequested


class Heartbeat:
    def __init__(self, claim, *, renew_seconds=None, clock=time.monotonic, on_beat=None, should_stop=None):
        self._claim = claim
        self._renew = settings.INDEX_LEASE_RENEW_SECONDS if renew_seconds is None else renew_seconds
        self._clock = clock
        self._on_beat = on_beat
        self._should_stop = should_stop
        self._last = clock()

    def __call__(self):
        if self._should_stop is not None and self._should_stop():
            raise ShutdownRequested(str(self._claim.job_id))
        now = self._clock()
        if now - self._last < self._renew:
            return
        if not queue.extend_lease(self._claim.job_id, self._claim.token):
            raise LeaseLost(str(self._claim.job_id))
        self._last = now
        if self._on_beat is not None:
            self._on_beat()
