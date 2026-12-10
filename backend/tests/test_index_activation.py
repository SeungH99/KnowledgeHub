"""활성 전환 트랜잭션과 실패 닫기(시스템 아키텍처 5.3 "활성화 트랜잭션", KH02 "유효 버전 색인 한 세트").

Document -> IndexJob 순서로 잠그고 문서 삭제 안 됨, 목표 일치, 임대 토큰 일치를 확인한 뒤에만 포인터를 바꾼다.
"""

import datetime
import uuid

import pytest
from django.utils import timezone

from library.documents import services
from library.documents.models import Chunk, Document, DocumentVersion, IndexJob
from library.embeddings.fake import FakeEmbedder
from library.folders.authority import admin_authority
from library.formats.blocks import Block
from library.formats.chunking import Chunk as ParsedChunk
from library.indexing import chunk_writer, finalize, queue
from library.documents.storage import StoredFile
from organizations.models import Membership
from tests.document_helpers import make_document, make_job, make_ready_document, make_version
from tests.factories import make_admin, make_org
from tests.index_helpers import queued_job, requester

pytestmark = pytest.mark.django_db

EMBEDDER = FakeEmbedder()


@pytest.fixture
def org():
    return make_org("가상조직 활성화")


@pytest.fixture
def user(org):
    return requester(org)


def with_chunks(claim, count=2):
    chunks = [ParsedChunk(n, (Block(f"{claim.job_id.hex[:6]} 본문 {n}", {"kind": "line", "start": n + 1, "end": n + 1}),)) for n in range(count)]
    chunk_writer.write_chunks(
        claim, chunks, EMBEDDER.embed_documents([chunk.text for chunk in chunks]),
        model_key=EMBEDDER.model_key, parser_version="kh-parse-test", chunk_spec={},
    )  # fmt: skip


def active_chunks(document):
    document.refresh_from_db()
    return Chunk.objects.filter(index_job_id=document.active_index_job_id).count()


def first_job_active(org, user):
    """첫 색인이 끝난 문서: (문서, 첫 버전, 첫 작업)."""
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")
    with_chunks(claim, 2)
    assert finalize.activate(claim, html_storage_key="org/x/html/v1/j1.html") == finalize.ACTIVATED
    return Document.objects.get(pk=job.document_id), DocumentVersion.objects.get(pk=job.version_id), IndexJob.objects.get(pk=job.id)


def test_activation_swaps_the_pointers_and_marks_version_and_job(org, user):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")
    with_chunks(claim, 3)

    result = finalize.activate(claim, html_storage_key="org/x/html/v1/j1.html")

    document = Document.objects.get(pk=job.document_id)
    version = DocumentVersion.objects.get(pk=job.version_id)
    job.refresh_from_db()
    assert result == finalize.ACTIVATED
    assert (document.active_version_id, document.active_index_job_id, document.target_index_job_id) == (version.id, job.id, job.id)
    assert (version.status, version.html_storage_key) == ("ACTIVE", "org/x/html/v1/j1.html")
    assert version.activated_at is not None
    assert (job.status, job.failure_code) == ("READY", None)
    assert job.finished_at is not None
    assert active_chunks(document) == 3


def test_a_replacement_supersedes_the_old_version_and_the_active_set_is_the_new_one(org, user):
    document, old_version, old_job = first_job_active(org, user)
    authority = admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))
    sha = f"{99:064x}"
    accepted = services.add_version(authority, document.id, StoredFile(key=f"org/{org.id}/sha256/{sha}", sha256=sha, byte_size=5, created=True), "md")
    claim = queue.claim_next("워커-2")
    with_chunks(claim, 5)

    result = finalize.activate(claim, html_storage_key="org/x/html/v2/j2.html")

    document.refresh_from_db()
    old_version.refresh_from_db()
    assert result == finalize.ACTIVATED
    assert document.active_version_id == accepted.version.id
    assert old_version.status == "SUPERSEDED"
    assert DocumentVersion.objects.get(pk=accepted.version.id).status == "ACTIVE"
    assert active_chunks(document) == 5
    assert Chunk.objects.filter(index_job_id=old_job.id).count() == 2  # 옛 세트는 남지만(정리는 나중) 활성 포인터가 아니다


def test_a_reindex_keeps_the_version_active_and_swaps_only_the_job_pointer(org, user):
    document, version, first_job = first_job_active(org, user)
    authority = admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))
    accepted = services.reindex_document(authority, document.id)
    claim = queue.claim_next("워커-1")
    with_chunks(claim, 4)

    result = finalize.activate(claim, html_storage_key="org/x/html/v1/j3.html")

    document.refresh_from_db()
    version.refresh_from_db()
    assert result == finalize.ACTIVATED
    assert (document.active_version_id, document.active_index_job_id) == (version.id, accepted.job.id)
    assert (version.status, version.html_storage_key) == ("ACTIVE", "org/x/html/v1/j3.html")
    assert active_chunks(document) == 4


def test_a_job_that_is_no_longer_the_target_fails_as_stale_and_the_active_set_stays(org, user):
    document, version, first_job = first_job_active(org, user)
    authority = admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))
    sha2, sha3 = f"{2:064x}", f"{3:064x}"
    v2 = services.add_version(authority, document.id, StoredFile(key=f"org/{org.id}/sha256/{sha2}", sha256=sha2, byte_size=5, created=True), "md")
    claim_v2 = queue.claim_next("워커-1")  # v2 작업을 가져간 뒤 느리게 돈다
    v3 = services.add_version(authority, document.id, StoredFile(key=f"org/{org.id}/sha256/{sha3}", sha256=sha3, byte_size=5, created=True), "md")
    with_chunks(claim_v2, 7)

    late = finalize.activate(claim_v2, html_storage_key="org/x/html/v2/j.html")

    document.refresh_from_db()
    assert late == "STALE_TARGET"
    job_v2 = IndexJob.objects.get(pk=v2.job.id)
    assert (job_v2.status, job_v2.failure_code, job_v2.next_action) == ("FAILED", "STALE_TARGET", "RETRY")
    assert DocumentVersion.objects.get(pk=v2.version.id).status == "DISCARDED"
    assert document.active_index_job_id == first_job.id
    assert active_chunks(document) == 2
    # v3가 이어서 끝나면 활성은 v3 한 세트다.
    claim_v3 = queue.claim_next("워커-2")
    with_chunks(claim_v3, 3)
    assert finalize.activate(claim_v3, html_storage_key="org/x/html/v3/j.html") == finalize.ACTIVATED
    document.refresh_from_db()
    assert document.active_version_id == v3.version.id
    assert active_chunks(document) == 3


def test_a_deleted_document_is_never_activated(org, user):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")
    with_chunks(claim, 2)
    services.delete_document(admin_authority(Membership.objects.get(org=org, user=make_admin(org).user)), job.document_id)

    result = finalize.activate(claim, html_storage_key="org/x/html/v1/j1.html")

    document = Document.objects.get(pk=job.document_id)
    job.refresh_from_db()
    assert result == "DOCUMENT_DELETED"
    assert (job.status, job.failure_code, job.next_action) == ("FAILED", "DOCUMENT_DELETED", "CONTACT_OPERATOR")
    assert document.active_version_id is None
    assert DocumentVersion.objects.get(pk=job.version_id).status == "DISCARDED"


def test_a_worker_that_lost_the_lease_changes_nothing(org, user):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")
    with_chunks(claim, 2)
    IndexJob.objects.filter(pk=job.id).update(lease_expires_at=timezone.now() - datetime.timedelta(seconds=1))
    takeover = queue.claim_next("워커-2")  # 만료된 임대를 다른 워커가 이어받는다

    result = finalize.activate(claim, html_storage_key="org/x/html/v1/j1.html")

    document = Document.objects.get(pk=job.document_id)
    job.refresh_from_db()
    assert result == finalize.LEASE_LOST
    assert (job.status, job.lease_token, document.active_index_job_id) == ("RUNNING", takeover.token, None)
    assert DocumentVersion.objects.get(pk=job.version_id).status == "INDEXING"


def test_an_expired_lease_that_nobody_took_over_may_still_activate(org, user):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")
    with_chunks(claim, 1)
    IndexJob.objects.filter(pk=job.id).update(lease_expires_at=timezone.now() - datetime.timedelta(seconds=30))

    assert finalize.activate(claim, html_storage_key="org/x/html/v1/j1.html") == finalize.ACTIVATED


def test_a_job_closed_by_the_attempt_limit_cannot_be_activated_by_its_old_worker(org, user, settings):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")
    with_chunks(claim, 1)
    IndexJob.objects.filter(pk=job.id).update(lease_expires_at=timezone.now() - datetime.timedelta(seconds=1), attempt=settings.INDEX_MAX_ATTEMPTS)
    assert queue.claim_next("워커-2") is None  # WORKER_LOST로 닫는다

    assert finalize.activate(claim, html_storage_key="org/x/html/v1/j1.html") == finalize.LEASE_LOST
    assert Document.objects.get(pk=job.document_id).active_index_job_id is None


# --- 실패 닫기 ---


def test_failing_the_current_target_marks_job_and_version_failed(org, user):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")

    assert finalize.fail(claim, "PARSE_TIMEOUT") is True

    job.refresh_from_db()
    version = DocumentVersion.objects.get(pk=job.version_id)
    assert (job.status, job.failure_code, job.next_action) == ("FAILED", "PARSE_TIMEOUT", "RETRY")
    assert job.finished_at is not None
    assert (version.status, version.failure_code) == ("FAILED", "PARSE_TIMEOUT")
    assert Document.objects.get(pk=job.document_id).target_index_job_id == job.id  # 재시도가 이 목표를 가리킨다


def test_a_failed_job_can_be_retried_through_the_existing_service(org, user):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")
    finalize.fail(claim, "EMBEDDING_FAILED")
    authority = admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))

    accepted = services.retry_job(authority, job.id)

    assert (accepted.job.kind, accepted.version.status) == ("RETRY", "VALIDATED")


def test_failing_a_reindex_of_the_active_version_leaves_that_version_active(org, user):
    document, version, first_job = first_job_active(org, user)
    authority = admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))
    services.reindex_document(authority, document.id)
    claim = queue.claim_next("워커-1")

    finalize.fail(claim, "EMBEDDING_FAILED")

    version.refresh_from_db()
    document.refresh_from_db()
    assert version.status == "ACTIVE"
    assert document.active_index_job_id == first_job.id
    assert active_chunks(document) == 2


def test_failing_a_job_that_is_no_longer_the_target_discards_its_version(org, user):
    document, version, first_job = first_job_active(org, user)
    authority = admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))
    sha = f"{5:064x}"
    v2 = services.add_version(authority, document.id, StoredFile(key=f"org/{org.id}/sha256/{sha}", sha256=sha, byte_size=5, created=True), "md")
    claim = queue.claim_next("워커-1")
    sha_b = f"{6:064x}"
    services.add_version(authority, document.id, StoredFile(key=f"org/{org.id}/sha256/{sha_b}", sha256=sha_b, byte_size=5, created=True), "md")

    finalize.fail(claim, "PARSE_TIMEOUT")

    assert DocumentVersion.objects.get(pk=v2.version.id).status == "DISCARDED"


def test_failing_with_a_lost_lease_writes_nothing(org, user):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")
    stale = queue.Claim(**{**claim.__dict__, "token": uuid.uuid4()})

    assert finalize.fail(stale, "PARSE_TIMEOUT") is False

    job.refresh_from_db()
    assert job.status == "RUNNING"


def test_the_public_message_is_left_to_the_failure_table(org, user):
    job = queued_job(org, user)
    claim = queue.claim_next("워커-1")

    finalize.fail(claim, "PARSE_RESOURCE_LIMIT")

    job.refresh_from_db()
    assert job.failure_message is None  # 정제된 문구는 failures.failure_body가 표에서 읽는다(파서 원문 오류는 작업 행에 두지 않는다)
    assert job.next_action == "REPLACE_FILE"
