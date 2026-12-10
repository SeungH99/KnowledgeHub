"""워커 종료(리뷰 지적 6·8): 종료 신호를 받으면 지금 작업을 깨끗이 내려놓는다. 임대를 반납하고 작업을 QUEUED로 되돌리되 시도 횟수는 쓰지 않는다.

파싱 자식은 새 세션에서 돈다. 터미널의 SIGINT가 자식에게 닿아 파싱 실패(PDF_CORRUPTED)로 잘못 닫히는 일이 없고, 종료는 부모가 정한다.
"""

import os
import signal
import subprocess
import sys
import threading
import time

import pytest
from django.db import connection, connections

from library.documents.models import DocumentVersion, IndexJob
from library.embeddings.fake import FakeEmbedder
from library.indexing import queue
from library.indexing.errors import ShutdownRequested
from library.indexing.heartbeat import Heartbeat
from library.indexing.parse_runner import run_parse
from library.indexing.processor import process_job
from library.indexing.worker import Worker
from tests import format_samples
from tests.factories import make_org
from tests.index_helpers import queued_job, requester, stored_job

MARKDOWN = "# 규정\n\n본문 문단입니다.\n".encode()
TARGET = "tests.parse_targets:"


@pytest.fixture
def org():
    return make_org("가상조직 종료")


# --- 부품 ---


@pytest.mark.django_db
def test_a_beat_with_the_stop_flag_set_raises_even_before_the_renewal_interval(org):
    queued_job(org, requester(org))
    claim = queue.claim_next("워커-1")
    stop = threading.Event()
    beat = Heartbeat(claim, renew_seconds=30, should_stop=stop.is_set)

    beat()
    stop.set()
    with pytest.raises(ShutdownRequested):
        beat()


@pytest.mark.django_db
def test_releasing_returns_the_job_to_the_queue_without_using_up_an_attempt(org):
    job = queued_job(org, requester(org))
    claim = queue.claim_next("워커-1")
    assert (IndexJob.objects.get(pk=job.pk).attempt, DocumentVersion.objects.get(pk=job.version_id).status) == (1, "INDEXING")

    assert queue.release_lease(claim) is True

    job.refresh_from_db()
    assert (job.status, job.attempt, job.lease_token, job.lease_owner, job.lease_expires_at, job.started_at) == ("QUEUED", 0, None, None, None, None)
    assert DocumentVersion.objects.get(pk=job.version_id).status == "VALIDATED"
    assert queue.claim_next("워커-2").job_id == job.id  # 바로 다른 워커가 가져갈 수 있다


@pytest.mark.django_db
def test_releasing_a_job_that_was_taken_over_changes_nothing(org):
    import uuid

    job = queued_job(org, requester(org))
    claim = queue.claim_next("워커-1")
    stale = queue.Claim(**{**claim.__dict__, "token": uuid.uuid4()})

    assert queue.release_lease(stale) is False
    assert IndexJob.objects.get(pk=job.pk).status == "RUNNING"


@pytest.mark.django_db
def test_a_shutdown_while_parsing_releases_the_job_and_never_closes_it_as_failed(org):
    job = stored_job(org, requester(org), MARKDOWN)
    claim = queue.claim_next("워커-1")

    def interrupted(format_name, path, **options):
        raise ShutdownRequested

    outcome = process_job(claim, FakeEmbedder(), parse=interrupted)

    job.refresh_from_db()
    assert outcome == "RELEASED"
    assert (job.status, job.attempt, job.failure_code) == ("QUEUED", 0, None)


@pytest.mark.django_db
def test_a_shutdown_while_waiting_for_the_embedding_provider_releases_the_job(org):
    job = stored_job(org, requester(org), MARKDOWN)
    claim = queue.claim_next("워커-1")

    class Slow:
        model_key = "fake-hash-1024"

        def embed_documents(self, texts, heartbeat=None):
            raise ShutdownRequested

    assert process_job(claim, Slow()) == "RELEASED"
    assert IndexJob.objects.get(pk=job.pk).status == "QUEUED"


@pytest.mark.django_db
def test_the_parse_child_runs_in_its_own_session_so_a_terminal_sigint_misses_it(tmp_path):
    path = tmp_path / "입력.md"
    path.write_text("# 가상\n본문", encoding="utf-8")

    result = run_parse("md", str(path), target=TARGET + "report_process_group")

    text = result.blocks[0].text
    assert f"pgid={os.getpgid(0)};" not in text
    assert f"sid={os.getsid(0)}" not in text


def test_a_child_whose_parent_vanished_ends_itself_at_its_own_wall_clock(tmp_path):
    path = tmp_path / "입력.md"
    path.write_text("# 가상\n본문", encoding="utf-8")
    started = time.monotonic()

    done = subprocess.run(
        [sys.executable, "-m", "library.indexing.parse_child", "--format", "md", "--input", str(path), "--result", str(tmp_path / "r.json"),
         "--rlimit", str(512 * 1024 * 1024), "--target", TARGET + "sleep_forever", "--wall-clock", "1"],
        cwd=os.getcwd(), env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings"}, timeout=30,
    )  # fmt: skip

    assert done.returncode == -signal.SIGALRM
    assert time.monotonic() - started < 15


# --- 워커 반복 ---


@pytest.mark.django_db(transaction=True)
def test_the_worker_stops_a_running_parse_and_hands_the_job_back(org, tmp_path):
    job = stored_job(org, requester(org), MARKDOWN)
    pids, stop = [], threading.Event()

    def slow_parse(format_name, path, **options):
        return run_parse(format_name, path, target=TARGET + "sleep_forever", on_start=pids.append, **options)

    threading.Timer(1.5, stop.set).start()
    instance = Worker("워커-시험", FakeEmbedder(), poll_seconds=0, liveness_path=str(tmp_path / "alive"), sleep=lambda s: None, parse=slow_parse)

    started = time.monotonic()
    instance.run(stop)

    job.refresh_from_db()
    assert time.monotonic() - started < 15
    assert (job.status, job.attempt, job.failure_code) == ("QUEUED", 0, None)
    assert DocumentVersion.objects.get(pk=job.version_id).status == "VALIDATED"
    assert not os.path.exists(f"/proc/{pids[-1]}")


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_a_real_signal_to_the_worker_process_group_hands_the_running_job_back(org, tmp_path, signum):
    pdf = tmp_path / "큰.pdf"
    format_samples.make_pdf(pdf, pages=100, markers=10)
    job = stored_job(org, requester(org), pdf.read_bytes(), format="pdf")
    env = {
        **os.environ,
        "POSTGRES_DB": connection.settings_dict["NAME"],
        "KH_EMBEDDING_BACKEND": "fake",
        "KH_WORKER_LIVENESS_FILE": str(tmp_path / "alive"),
    }
    from django.conf import settings

    env["KH_ORIGINAL_STORAGE_ROOT"] = settings.ORIGINAL_STORAGE_ROOT
    process = subprocess.Popen(
        [sys.executable, "manage.py", "run_index_worker", "--poll-seconds", "0.2"], cwd=os.getcwd(), env=env, start_new_session=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        deadline = time.monotonic() + 60
        while IndexJob.objects.get(pk=job.pk).status != "RUNNING":
            assert time.monotonic() < deadline and process.poll() is None, "워커가 작업을 가져가지 않았다"
            time.sleep(0.1)
        time.sleep(1.5)  # 파싱 자식이 돌고 있다
        os.killpg(process.pid, signum)  # 터미널 Ctrl-C처럼 프로세스 그룹 전체에
        assert process.wait(timeout=30) == 0
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
        connections.close_all()

    job.refresh_from_db()
    assert (job.status, job.attempt, job.failure_code) == ("QUEUED", 0, None)
    assert DocumentVersion.objects.get(pk=job.version_id).status == "VALIDATED"
