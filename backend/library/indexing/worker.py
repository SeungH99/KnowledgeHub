"""색인 워커 반복(시스템 아키텍처 5.3, OPEN-07·12). 폴링 주기마다 작업 하나를 가져와 끝까지 처리하고 다음으로 간다. 워커 하나는 한 번에 작업 하나(파싱 동시 1개)다.

- 가져올 작업이 없으면 폴링 주기(INDEX_POLL_SECONDS)만큼 기다린다. 종료 신호(stop)를 받으면 지금 작업을 끝내고 멈춘다(임대를 남기지 않는다).
- 작업 하나의 실패(한도 초과, 임베딩 오류, 예상 밖 예외)는 그 작업만 닫고 반복은 이어진다(processor.process_job이 닫는다).
- DB 연결 오류는 연결을 닫고 폴링 주기만큼 쉰 뒤 다시 시도한다(워커가 죽지 않는다).
- 컨테이너 상태 확인용으로 `liveness_path` 파일의 수정 시각을 갱신한다(반복마다, 임대 연장 때마다).
"""

import logging
import os
import time

from django.conf import settings
from django.db import DatabaseError, connections

from library.indexing import queue
from library.indexing.heartbeat import Heartbeat
from library.indexing.parse_runner import run_parse
from library.indexing.processor import process_job

logger = logging.getLogger("kh.index")


class Worker:
    def __init__(self, owner, embedder, *, poll_seconds=None, liveness_path=None, sleep=None, parse=run_parse, process=process_job):
        self.owner = owner
        self._embedder = embedder
        self._poll = settings.INDEX_POLL_SECONDS if poll_seconds is None else poll_seconds
        self._liveness_path = liveness_path
        self._sleep = sleep
        self._parse = parse
        self._process = process

    def touch(self):
        if self._liveness_path:
            with open(self._liveness_path, "a"):
                os.utime(self._liveness_path)

    def run_one(self):
        """작업 하나를 가져와 처리한다. 처리했으면 True, 가져올 작업이 없으면 False다."""
        self.touch()
        claim = queue.claim_next(self.owner)
        if claim is None:
            return False
        started = time.monotonic()
        outcome = self._process(claim, self._embedder, parse=self._parse, heartbeat=Heartbeat(claim, on_beat=self.touch))
        logger.info("job done: job=%s attempt=%s outcome=%s seconds=%.2f", claim.job_id, claim.attempt, outcome, time.monotonic() - started)
        return True

    def run_until_idle(self):
        """큐가 빌 때까지 처리하고 처리한 작업 수를 돌려준다(`--once`와 시험이 쓴다)."""
        handled = 0
        while self.run_one():
            handled += 1
        return handled

    def run(self, stop):
        """stop(threading.Event)이 설 때까지 반복한다."""
        wait = self._sleep or stop.wait
        while not stop.is_set():
            try:
                handled = self.run_one()
            except DatabaseError:
                logger.exception("database error; reconnecting")
                connections.close_all()
                handled = False
            if not handled and not stop.is_set():
                wait(self._poll)
