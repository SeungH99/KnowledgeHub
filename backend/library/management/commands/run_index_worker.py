import logging
import os
import signal
import socket
import threading

from django.conf import settings
from django.core.management.base import BaseCommand

from library.embeddings.backend import get_embedder
from library.indexing.worker import Worker


class Command(BaseCommand):
    help = "색인 워커: IndexJob 행(큐)을 가져와 파싱, 임베딩, 청크 쓰기, 활성 전환을 한다(시스템 아키텍처 5.3). 종료 신호를 받으면 지금 작업을 끝내고 멈춘다."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="큐가 빌 때까지 처리하고 끝낸다(기본은 계속 폴링).")
        parser.add_argument("--poll-seconds", type=float, default=None, help="가져올 작업이 없을 때 기다리는 초(기본 INDEX_POLL_SECONDS).")
        parser.add_argument("--owner", default=None, help="임대 소유자 이름(기본 호스트:PID).")

    def handle(self, *args, **options):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        owner = options["owner"] or f"{socket.gethostname()}:{os.getpid()}"
        embedder = get_embedder()
        worker = Worker(owner, embedder, poll_seconds=options["poll_seconds"], liveness_path=settings.INDEX_WORKER_LIVENESS_FILE)
        self.stdout.write(f"색인 워커 시작: owner={owner} embedding={embedder.model_key}")
        if options["once"]:
            self.stdout.write(f"처리한 작업 {worker.run_until_idle()}개")
            return
        stop = threading.Event()
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stop.set())
        worker.run(stop)
        self.stdout.write("색인 워커 종료")
