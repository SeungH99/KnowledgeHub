"""워커 반복과 관리 명령 `run_index_worker`(시스템 아키텍처 5.3, OPEN-07·12).

완료 조건: 한도를 넘는 작업은 그 작업만 실패하고 워커는 계속 돈다. 파싱 자식 프로세스는 진짜이고 임베딩은 결정적 가짜다.
"""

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


def test_a_stop_request_hands_the_current_job_back_and_ends_the_loop(org, liveness):
    for number in range(3):
        stored_job(org, requester(org), MARKDOWN + f"{number}".encode(), minute=number)
    stop = threading.Event()

    def stop_while_processing_the_first(claim, embedder, **options):
        stop.set()
        return process_job(claim, embedder, **options)

    instance = Worker("워커-시험", FakeEmbedder(), poll_seconds=0, liveness_path=liveness, sleep=lambda s: None, process=stop_while_processing_the_first)

    instance.run(stop)

    # 첫 작업은 종료 요청을 받고 큐로 돌아갔다(시도 횟수를 쓰지 않았다). 나머지는 건드리지 않았다.
    assert IndexJob.objects.filter(status="QUEUED").count() == 3
    assert set(IndexJob.objects.values_list("attempt", flat=True)) == {0}
    assert Chunk.objects.count() == 0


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


# --- 워커 중단과 최대 시도(KH02 "커밋 후 워커 부재·워커 중단·최대 시도 초과") ---


def expire_lease(job):
    import datetime

    from django.utils import timezone

    IndexJob.objects.filter(pk=job.pk).update(lease_expires_at=timezone.now() - datetime.timedelta(seconds=1))


def test_a_job_a_dead_worker_left_behind_is_finished_by_another_worker_with_one_chunk_set(org, liveness):
    job = stored_job(org, requester(org), MARKDOWN)
    dead = queue.claim_next("죽은-워커")  # 가져간 뒤 아무것도 못 하고 사라진다
    expire_lease(job)

    handled = worker(liveness).run_until_idle()

    job.refresh_from_db()
    document = Document.objects.get(pk=job.document_id)
    assert (handled, job.status, job.attempt, job.lease_owner) == (1, "READY", 2, "워커-시험")
    assert job.lease_token != dead.token
    assert document.active_index_job_id == job.id
    assert Chunk.objects.filter(index_job_id=job.id).count() == 1


def test_a_worker_that_died_after_writing_chunks_leaves_no_duplicate_set(org, liveness):
    from library.embeddings.fake import FakeEmbedder as Fake
    from library.formats.blocks import Block
    from library.formats.chunking import Chunk as ParsedChunk
    from library.indexing import chunk_writer

    job = stored_job(org, requester(org), MARKDOWN)
    dead = queue.claim_next("죽은-워커")
    stale_chunks = [ParsedChunk(n, (Block(f"남은 청크 {n}", {"kind": "line", "start": n + 1, "end": n + 1}),)) for n in range(3)]
    chunk_writer.write_chunks(dead, stale_chunks, Fake().embed_documents([c.text for c in stale_chunks]), model_key="fake-hash-1024", parser_version="old", chunk_spec={})
    expire_lease(job)

    worker(liveness).run_until_idle()

    document = Document.objects.get(pk=job.document_id)
    assert Chunk.objects.filter(index_job_id=document.active_index_job_id).count() == 1
    assert not Chunk.objects.filter(text__startswith="남은 청크").exists()


def test_a_job_that_keeps_killing_workers_is_closed_after_the_maximum_attempts_and_the_queue_goes_on(org, liveness, settings):
    user = requester(org)
    poison = stored_job(org, user, MARKDOWN, minute=0)
    healthy = stored_job(org, user, MARKDOWN + b"\n\xeb\x81\x9d\n", minute=1)
    for _ in range(settings.INDEX_MAX_ATTEMPTS):
        assert queue.claim_next("죽는-워커").job_id == poison.id  # 처리하지 못하고 임대만 만료된다
        expire_lease(poison)

    handled = worker(liveness).run_until_idle()

    poison.refresh_from_db()
    assert handled == 1
    assert (poison.status, poison.failure_code, poison.next_action, poison.attempt) == ("FAILED", "WORKER_LOST", "CONTACT_OPERATOR", settings.INDEX_MAX_ATTEMPTS)
    assert IndexJob.objects.get(pk=healthy.pk).status == "READY"
