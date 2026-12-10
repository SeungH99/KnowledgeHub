"""워커 반복과 관리 명령 `run_index_worker`(시스템 아키텍처 5.3, OPEN-07·12).

완료 조건: 한도를 넘는 작업은 그 작업만 실패하고 워커는 계속 돈다. 파싱 자식 프로세스는 진짜이고 임베딩은 결정적 가짜다.
"""

import functools
import os
import threading

import pytest
from django.core.management import call_command
from django.db import OperationalError, connections

from library.documents.models import Chunk, Document, IndexJob
from library.embeddings.fake import FakeEmbedder
from library.indexing import queue
from library.indexing.parse_runner import run_parse
from library.indexing.processor import process_job
from library.indexing.worker import Worker
from tests import format_samples
from tests.factories import make_org
from tests.index_helpers import requester, stored_job

pytestmark = pytest.mark.django_db(transaction=True)

MARKDOWN = "# 규정\n\n본문 문단입니다.\n".encode()


@pytest.fixture
def org():
    return make_org("가상조직 워커")


@pytest.fixture
def liveness(tmp_path):
    return str(tmp_path / "alive")


def worker(liveness, **options):
    return Worker("워커-시험", FakeEmbedder(), poll_seconds=0, liveness_path=liveness, sleep=lambda seconds: None, **options)


def memory_bomb_parse(format_name, path, **options):
    """내용이 BOMB로 시작하는 원본은 실제 RLIMIT_AS 아래에서 메모리를 끝없이 잡는 처리 함수로, 나머지는 실제 파이프라인으로 처리한다."""
    with open(path, "rb") as handle:
        bomb = handle.read(4) == b"BOMB"
    target = "tests.parse_targets:allocate_until_memory_error" if bomb else "library.formats.pipeline:process"
    return run_parse(format_name, path, target=target, **options)


def test_draining_processes_every_queued_job_and_stops_when_idle(org, liveness):
    jobs = [stored_job(org, requester(org), MARKDOWN + f"{n}".encode(), minute=n) for n in range(3)]

    handled = worker(liveness).run_until_idle()

    assert handled == 3
    assert set(IndexJob.objects.filter(pk__in=[job.pk for job in jobs]).values_list("status", flat=True)) == {"READY"}
    assert Document.objects.filter(active_index_job__isnull=False).count() == 3


def test_a_job_over_the_memory_limit_fails_alone_and_the_worker_keeps_going(org, liveness):
    user = requester(org)
    first = stored_job(org, user, MARKDOWN, minute=0)
    bomb = stored_job(org, user, b"BOMB\n# \xea\xb7\x9c\xec\xa0\x95\n", minute=1)
    last = stored_job(org, user, MARKDOWN + b"\n\xeb\x81\x9d\n", minute=2)

    handled = worker(liveness, parse=memory_bomb_parse).run_until_idle()

    assert handled == 3
    assert IndexJob.objects.get(pk=first.pk).status == "READY"
    failed = IndexJob.objects.get(pk=bomb.pk)
    assert (failed.status, failed.failure_code, failed.next_action) == ("FAILED", "PARSE_RESOURCE_LIMIT", "REPLACE_FILE")
    assert IndexJob.objects.get(pk=last.pk).status == "READY"


def test_a_pdf_over_the_page_limit_fails_alone_with_its_own_code(org, liveness, tmp_path, settings):
    path = tmp_path / "많은쪽.pdf"
    format_samples.make_simple_pdf(path, [["가상 문단"] for _ in range(settings.PDF_MAX_PAGES + 1)])
    user = requester(org)
    big = stored_job(org, user, path.read_bytes(), format="pdf", minute=0)
    small = stored_job(org, user, MARKDOWN, minute=1)

    worker(liveness).run_until_idle()

    assert IndexJob.objects.get(pk=big.pk).failure_code == "PDF_PAGE_LIMIT"
    assert IndexJob.objects.get(pk=small.pk).status == "READY"


def test_a_database_error_does_not_end_the_worker(org, liveness, monkeypatch):
    stored_job(org, requester(org), MARKDOWN)
    real_claim = queue.claim_next
    failures = []

    def flaky(owner, **kwargs):
        if not failures:
            failures.append(1)
            raise OperationalError("가상 연결 끊김")
        return real_claim(owner, **kwargs)

    monkeypatch.setattr(queue, "claim_next", flaky)
    stop = threading.Event()
    sleeps = []
    instance = Worker("워커-시험", FakeEmbedder(), poll_seconds=0, liveness_path=liveness, sleep=lambda seconds: sleeps.append(seconds) or (stop.set() if len(sleeps) > 2 else None))

    instance.run(stop)

    assert failures == [1]
    assert IndexJob.objects.filter(status="READY").count() == 1


def test_an_idle_worker_sleeps_the_poll_interval_between_polls(org, liveness, settings):
    sleeps = []
    stop = threading.Event()
    instance = Worker(
        "워커-시험", FakeEmbedder(), poll_seconds=settings.INDEX_POLL_SECONDS, liveness_path=liveness,
        sleep=lambda seconds: sleeps.append(seconds) or (stop.set() if len(sleeps) == 3 else None),
    )  # fmt: skip

    instance.run(stop)

    assert sleeps == [settings.INDEX_POLL_SECONDS] * 3


def test_a_stop_request_ends_the_loop_after_the_current_job(org, liveness):
    for number in range(3):
        stored_job(org, requester(org), MARKDOWN + f"{number}".encode(), minute=number)
    stop = threading.Event()

    def stop_while_processing_the_first(claim, embedder, **options):
        stop.set()
        return process_job(claim, embedder, **options)

    instance = Worker("워커-시험", FakeEmbedder(), poll_seconds=0, liveness_path=liveness, sleep=lambda s: None, process=stop_while_processing_the_first)

    instance.run(stop)

    assert IndexJob.objects.filter(status="READY").count() == 1
    assert IndexJob.objects.filter(status="QUEUED").count() == 2


def test_the_liveness_file_is_touched_for_the_container_health_check(org, liveness):
    assert not os.path.exists(liveness)

    worker(liveness).run_until_idle()

    assert os.path.exists(liveness)


def test_two_workers_share_the_queue_without_double_work(org, liveness):
    users = [requester(org) for _ in range(6)]
    jobs = [stored_job(org, user, MARKDOWN + f"{number}".encode(), minute=number) for number, user in enumerate(users) for _ in range(2)]
    # 같은 내용의 파일이라 원본은 하나를 가리킨다. 작업은 12개다.
    results = []

    def drain(name):
        try:
            results.append(Worker(name, FakeEmbedder(), poll_seconds=0, liveness_path=liveness + name, sleep=lambda s: None).run_until_idle())
        finally:
            connections.close_all()

    threads = [threading.Thread(target=drain, args=(name,)) for name in ("워커-1", "워커-2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)

    assert sum(results) == 12
    assert set(IndexJob.objects.values_list("status", "attempt")) == {("READY", 1)}
    assert Document.objects.filter(active_index_job__isnull=False).count() == 12
    for document in Document.objects.all():
        assert Chunk.objects.filter(index_job_id=document.active_index_job_id).count() == 1
    assert len(jobs) == 12


# --- 관리 명령 ---


def test_the_command_in_once_mode_drains_the_queue_and_exits(org, settings, tmp_path):
    settings.INDEX_WORKER_LIVENESS_FILE = str(tmp_path / "alive")
    job = stored_job(org, requester(org), MARKDOWN)

    call_command("run_index_worker", "--once", "--poll-seconds", "0")

    assert IndexJob.objects.get(pk=job.pk).status == "READY"
    assert os.path.exists(settings.INDEX_WORKER_LIVENESS_FILE)
