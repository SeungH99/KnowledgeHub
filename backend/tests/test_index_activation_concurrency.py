"""활성 전환 경합(완료 조건 "워커 중단·최대 시도·구버전 늦은 완료·삭제 경합에서 활성 청크 한 세트", KH02). 실제 PostgreSQL 트랜잭션과 연결 여러 개를 쓴다."""

import datetime
import threading

import pytest
from django.db import connections
from django.utils import timezone

from library.documents import services
from library.documents.models import Chunk, Document, DocumentVersion, IndexJob
from library.documents.storage import StoredFile
from library.embeddings.fake import FakeEmbedder
from library.folders.authority import admin_authority
from library.formats.blocks import Block
from library.formats.chunking import Chunk as ParsedChunk
from library.indexing import chunk_writer, finalize, queue
from organizations.models import Membership
from tests.factories import make_admin, make_org
from tests.index_helpers import queued_job, requester

pytestmark = pytest.mark.django_db(transaction=True)

ROUNDS = 15
EMBEDDER = FakeEmbedder()


@pytest.fixture
def org():
    return make_org("가상조직 활성화 경합")


@pytest.fixture
def authority(org):
    return admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))


def run_together(calls):
    barrier = threading.Barrier(len(calls))
    results = [None] * len(calls)

    def runner(index, call):
        try:
            barrier.wait()
            results[index] = call()
        except BaseException as exc:  # noqa: BLE001
            results[index] = exc
        finally:
            connections.close_all()

    threads = [threading.Thread(target=runner, args=(index, call)) for index, call in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive(), "교착: 스레드가 끝나지 않았다"
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return results


def with_chunks(claim, count):
    chunks = [ParsedChunk(n, (Block(f"{claim.job_id.hex[:6]} 본문 {n}", {"kind": "line", "start": n + 1, "end": n + 1}),)) for n in range(count)]
    chunk_writer.write_chunks(
        claim, chunks, EMBEDDER.embed_documents([chunk.text for chunk in chunks]),
        model_key=EMBEDDER.model_key, parser_version="kh-parse-test", chunk_spec={},
    )  # fmt: skip


def stored(number):
    sha = f"{number:064x}"
    return StoredFile(key=f"org/x/sha256/{sha}", sha256=sha, byte_size=5, created=True)


def active_chunk_job_ids(document):
    document.refresh_from_db()
    return set(Chunk.objects.filter(index_job_id=document.active_index_job_id).values_list("index_job_id", flat=True))


def test_activation_racing_a_delete_ends_in_one_consistent_state(org, authority):
    outcomes = set()
    for _ in range(ROUNDS):
        user = requester(org)
        job = queued_job(org, user)
        claim = queue.claim_next("워커-1")
        with_chunks(claim, 2)

        activation, deletion = run_together(
            [lambda: finalize.activate(claim, html_storage_key="org/x/html/v/j.html"), lambda: services.delete_document(authority, job.document_id)]
        )

        document = Document.objects.get(pk=job.document_id)
        job.refresh_from_db()
        assert document.deleted_at is not None
        if activation == finalize.ACTIVATED:
            assert (job.status, document.active_index_job_id) == ("READY", job.id)
        else:
            assert activation == finalize.DOCUMENT_DELETED
            assert (job.status, job.failure_code, document.active_index_job_id) == ("FAILED", "DOCUMENT_DELETED", None)
        outcomes.add(activation)
    assert outcomes <= {finalize.ACTIVATED, finalize.DOCUMENT_DELETED}


def test_two_versions_finishing_together_leave_exactly_the_targets_set_active(org, authority):
    for _ in range(ROUNDS):
        user = requester(org)
        base = queued_job(org, user)
        first = queue.claim_next("워커-0")
        with_chunks(first, 1)
        assert finalize.activate(first, html_storage_key="org/x/html/v1/j.html") == finalize.ACTIVATED
        document = Document.objects.get(pk=base.document_id)
        v2 = services.add_version(authority, document.id, stored(int.from_bytes(user.id.to_bytes(4, "big"), "big") * 10 + 2), "md")
        claim_v2 = queue.claim_next("워커-1")
        v3 = services.add_version(authority, document.id, stored(int.from_bytes(user.id.to_bytes(4, "big"), "big") * 10 + 3), "md")
        claim_v3 = queue.claim_next("워커-2")
        with_chunks(claim_v2, 4)
        with_chunks(claim_v3, 6)

        late, current = run_together(
            [lambda: finalize.activate(claim_v2, html_storage_key="org/x/html/v2/j.html"), lambda: finalize.activate(claim_v3, html_storage_key="org/x/html/v3/j.html")]
        )

        document.refresh_from_db()
        assert (late, current) == (finalize.STALE_TARGET, finalize.ACTIVATED)
        assert document.active_version_id == v3.version.id
        assert active_chunk_job_ids(document) == {v3.job.id}
        assert Chunk.objects.filter(index_job_id=document.active_index_job_id).count() == 6
        statuses = dict(DocumentVersion.objects.filter(document=document).values_list("version_no", "status"))
        assert statuses == {1: "SUPERSEDED", 2: "DISCARDED", 3: "ACTIVE"}


def test_an_expired_job_taken_over_while_its_old_worker_finishes_has_one_winner(org):
    for _ in range(ROUNDS):
        user = requester(org)
        job = queued_job(org, user)
        old = queue.claim_next("워커-1")
        with_chunks(old, 3)
        IndexJob.objects.filter(pk=job.id).update(lease_expires_at=timezone.now() - datetime.timedelta(seconds=1))

        finished, takeover = run_together(
            [lambda: finalize.activate(old, html_storage_key="org/x/html/v1/j.html"), lambda: queue.claim_next("워커-2")]
        )

        document = Document.objects.get(pk=job.document_id)
        job.refresh_from_db()
        if finished == finalize.ACTIVATED:
            assert takeover is None and job.status == "READY"
            assert active_chunk_job_ids(document) == {job.id}
        else:
            assert finished == finalize.LEASE_LOST and takeover is not None
            assert (job.status, job.lease_token, document.active_index_job_id) == ("RUNNING", takeover.token, None)
        assert Chunk.objects.filter(index_job_id=document.active_index_job_id).count() in (0, 3)
