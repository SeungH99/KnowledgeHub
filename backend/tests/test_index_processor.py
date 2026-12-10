"""한 작업의 처리(시스템 아키텍처 5.3): 원본 읽기 -> 파싱 자식 프로세스 -> 버전별 정화 HTML 저장 -> 임베딩 -> 청크 쓰기 -> 활성 전환.

파싱은 기본이 진짜 자식 프로세스이고, 실패 경로 시험만 parse 함수를 바꿔 끼운다. 임베딩은 결정적 가짜 클라이언트다(네트워크 없음).
"""

import uuid

import pytest

from library.documents import services
from library.documents.models import Chunk, ChunkBlock, ChunkEmbedding, Document, DocumentVersion, IndexJob
from library.documents import storage
from library.embeddings.errors import EmbeddingFailed
from library.embeddings.fake import FakeEmbedder
from library.folders.authority import admin_authority
from library.indexing import finalize, queue
from library.indexing.parse_runner import ParseFailed, run_parse
from library.indexing.processor import PARSER_VERSION, process_job
from organizations.models import Membership
from tests import format_samples
from tests.factories import make_admin, make_org
from tests.index_helpers import requester, stored_job

pytestmark = pytest.mark.django_db

MARKDOWN = "# 출장비 규정\n\n정산은 매월 말일까지 한다.\n\n## 증빙\n\n영수증을 첨부한다.\n".encode()


@pytest.fixture
def org():
    return make_org("가상조직 처리")


@pytest.fixture
def user(org):
    return requester(org)


@pytest.fixture
def authority(org):
    return admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))


def run(job, embedder=None, **options):
    claim = queue.claim_next("워커-1")
    assert claim.job_id == job.id
    return claim, process_job(claim, embedder or FakeEmbedder(), **options)


def refreshed(job):
    job.refresh_from_db()
    return job


# --- 정상 경로 ---


def test_a_markdown_job_ends_active_with_chunks_blocks_embeddings_and_the_stored_html(org, user):
    job = stored_job(org, user, MARKDOWN)

    _, outcome = run(job)

    document = Document.objects.get(pk=job.document_id)
    version = DocumentVersion.objects.get(pk=job.version_id)
    job = refreshed(job)
    assert outcome == finalize.ACTIVATED
    assert (job.status, job.parser_version, job.embedding_model) == ("READY", PARSER_VERSION, "fake-hash-1024")
    assert job.chunk_spec == {"max_chars": 800}
    assert (document.active_version_id, document.active_index_job_id, version.status) == (version.id, job.id, "ACTIVE")
    chunks = Chunk.objects.filter(index_job_id=job.id)
    assert chunks.count() == 1
    assert ChunkBlock.objects.filter(chunk__index_job_id=job.id).count() == 4
    assert ChunkEmbedding.objects.filter(chunk__index_job_id=job.id).count() == 1
    assert version.html_storage_key == f"org/{org.id}/html/{version.id}/{job.id}.html"
    with storage.open_original(version.html_storage_key) as handle:
        html = handle.read().decode()
    assert html.count("data-loc=") == 4 and "<script" not in html


def test_the_chunk_text_is_what_was_embedded(org, user):
    job = stored_job(org, user, MARKDOWN)
    run(job)

    chunk = Chunk.objects.get(index_job_id=job.id)
    stored_vector = ChunkEmbedding.objects.get(chunk=chunk).embedding

    assert list(stored_vector) == pytest.approx(FakeEmbedder().embed_query(chunk.text))


def test_a_text_job_also_ends_active(org, user):
    job = stored_job(org, user, "첫 문단입니다.\n\n둘째 문단입니다.\n".encode(), format="txt")

    _, outcome = run(job)

    assert outcome == finalize.ACTIVATED
    assert Chunk.objects.filter(index_job_id=job.id).count() == 1


def test_a_pdf_job_has_chunks_but_no_stored_html(org, user, tmp_path):
    path = tmp_path / "가상.pdf"
    format_samples.make_pdf(path, pages=2, markers=2)
    job = stored_job(org, user, path.read_bytes(), format="pdf")

    _, outcome = run(job)

    assert outcome == finalize.ACTIVATED
    assert DocumentVersion.objects.get(pk=job.version_id).html_storage_key is None
    assert Chunk.objects.filter(index_job_id=job.id).count() >= 1


def test_a_reindex_rewrites_the_set_and_moves_the_active_pointer(org, user, authority):
    first = stored_job(org, user, MARKDOWN)
    run(first)
    document = Document.objects.get(pk=first.document_id)
    accepted = services.reindex_document(authority, document.id)

    claim = queue.claim_next("워커-1")
    outcome = process_job(claim, FakeEmbedder())

    document.refresh_from_db()
    assert outcome == finalize.ACTIVATED and claim.job_id == accepted.job.id
    assert document.active_index_job_id == accepted.job.id
    assert Chunk.objects.filter(index_job_id=document.active_index_job_id).count() == 1
    assert DocumentVersion.objects.get(pk=first.version_id).html_storage_key.endswith(f"{accepted.job.id}.html")


# --- 실패 경로 ---


def test_a_parse_failure_closes_only_that_job_with_the_childs_code(org, user):
    bad = stored_job(org, user, MARKDOWN, minute=0)
    good = stored_job(org, requester(org), MARKDOWN, minute=1)

    def failing_parse(format_name, path, **options):
        raise ParseFailed("PARSE_RESOURCE_LIMIT", "REPLACE_FILE", "메모리", 400_000)

    run(bad, parse=failing_parse)
    _, outcome = run(good)

    bad = refreshed(bad)
    assert (bad.status, bad.failure_code, bad.next_action) == ("FAILED", "PARSE_RESOURCE_LIMIT", "REPLACE_FILE")
    assert DocumentVersion.objects.get(pk=bad.version_id).status == "FAILED"
    assert outcome == finalize.ACTIVATED


def test_a_scanned_pdf_without_any_text_fails_as_no_text(org, user, tmp_path):
    path = tmp_path / "스캔.pdf"
    format_samples.make_simple_pdf(path, [[]])
    job = stored_job(org, user, path.read_bytes(), format="pdf")

    _, outcome = run(job)

    job = refreshed(job)
    assert outcome == "PDF_NO_TEXT"
    assert (job.failure_code, job.next_action) == ("PDF_NO_TEXT", "REPLACE_FILE")


def test_an_embedding_failure_is_retryable_and_the_retry_activates(org, user, authority):
    job = stored_job(org, user, MARKDOWN)

    class Down:
        model_key = "fake-hash-1024"

        def embed_documents(self, texts, heartbeat=None):
            raise EmbeddingFailed("임베딩 공급자가 HTTP 503로 거절했습니다.")

    _, outcome = run(job, Down())

    job = refreshed(job)
    assert outcome == "EMBEDDING_FAILED"
    assert (job.status, job.failure_code, job.next_action) == ("FAILED", "EMBEDDING_FAILED", "RETRY")
    assert Chunk.objects.count() == 0
    assert Document.objects.get(pk=job.document_id).active_version_id is None

    accepted = services.retry_job(authority, job.id)
    retry_claim = queue.claim_next("워커-1")
    assert retry_claim.job_id == accepted.job.id
    assert process_job(retry_claim, FakeEmbedder()) == finalize.ACTIVATED
    assert Document.objects.get(pk=job.document_id).active_index_job_id == accepted.job.id


def test_an_unexpected_error_closes_the_job_instead_of_crashing_the_worker(org, user):
    job = stored_job(org, user, MARKDOWN)

    class Broken:
        model_key = "fake-hash-1024"

        def embed_documents(self, texts, heartbeat=None):
            raise RuntimeError("가상 버그")

    _, outcome = run(job, Broken())

    assert outcome == "INTERNAL_ERROR"
    assert refreshed(job).failure_code == "INTERNAL_ERROR"


def test_a_missing_original_fails_the_job(org, user, settings, tmp_path):
    job = stored_job(org, user, MARKDOWN)
    storage.delete(DocumentVersion.objects.get(pk=job.version_id).storage_key)

    _, outcome = run(job)

    assert outcome == "INTERNAL_ERROR"


def test_a_job_that_is_no_longer_the_target_is_closed_before_any_parsing(org, user, authority):
    job = stored_job(org, user, MARKDOWN)
    claim = queue.claim_next("워커-1")
    Document.objects.filter(pk=job.document_id).update(target_index_job_id=None)
    parsed = []

    outcome = process_job(claim, FakeEmbedder(), parse=lambda *args, **kwargs: parsed.append(1))

    assert (outcome, parsed) == ("STALE_TARGET", [])
    assert refreshed(job).failure_code == "STALE_TARGET"


def test_a_deleted_document_is_closed_before_any_parsing(org, user, authority):
    job = stored_job(org, user, MARKDOWN)
    claim = queue.claim_next("워커-1")
    services.delete_document(authority, job.document_id)
    parsed = []

    outcome = process_job(claim, FakeEmbedder(), parse=lambda *args, **kwargs: parsed.append(1))

    assert (outcome, parsed) == ("DOCUMENT_DELETED", [])


def test_a_worker_that_loses_the_lease_while_parsing_writes_nothing(org, user):
    job = stored_job(org, user, MARKDOWN)
    claim = queue.claim_next("워커-1")

    def parse_while_another_worker_takes_over(format_name, path, **options):
        IndexJob.objects.filter(pk=job.id).update(lease_token=uuid.uuid4())
        return run_parse(format_name, path, **options)

    outcome = process_job(claim, FakeEmbedder(), parse=parse_while_another_worker_takes_over)

    assert outcome == finalize.LEASE_LOST
    assert Chunk.objects.count() == 0
    assert refreshed(job).status == "RUNNING"
    assert Document.objects.get(pk=job.document_id).active_version_id is None


def test_the_parse_wait_and_the_embedding_batches_beat_the_heartbeat(org, user):
    job = stored_job(org, user, MARKDOWN)
    claim = queue.claim_next("워커-1")
    beats = []
    seen_options = {}

    def parse(format_name, path, **options):
        seen_options.update(options)
        options["heartbeat"]()
        return run_parse(format_name, path, **options)

    class Counting(FakeEmbedder):
        def embed_documents(self, texts, heartbeat=None):
            heartbeat()
            return super().embed_documents(texts)

    process_job(claim, Counting(), parse=parse, heartbeat=lambda: beats.append(1))

    assert callable(seen_options["heartbeat"])
    assert len(beats) >= 2


def test_the_stored_html_of_a_failed_activation_is_not_pointed_at_by_the_version(org, user, authority):
    job = stored_job(org, user, MARKDOWN)
    claim = queue.claim_next("워커-1")

    def retarget_during_parse(format_name, path, **options):
        Document.objects.filter(pk=job.document_id).update(target_index_job_id=None)
        return run_parse(format_name, path, **options)

    # 사전 검사는 이미 지나갔고 활성화에서 STALE_TARGET이 난다. 버전은 그 HTML을 가리키지 않는다.
    outcome = process_job(claim, FakeEmbedder(), parse=lambda *a, **k: retarget_during_parse(*a, **k))

    assert outcome == "STALE_TARGET"
    assert DocumentVersion.objects.get(pk=job.version_id).html_storage_key is None


# --- 리뷰 지적 1: 거대한 블록 하나 ---


def test_a_one_million_character_single_line_indexes_to_ready_and_keeps_its_full_text_for_keyword_search(org, user):
    job = stored_job(org, user, ("가" * 1_000_000).encode(), format="txt")

    _, outcome = run(job)

    assert outcome == finalize.ACTIVATED
    chunk = Chunk.objects.get(index_job_id=job.id)
    assert len(chunk.text) == 1_000_000


def test_the_voyage_client_never_sends_that_block_whole(org, user, settings):
    import json

    from library.embeddings.voyage import VoyageEmbedder

    sent = []

    def stub(url, headers, body, timeout):
        inputs = json.loads(body)["input"]
        sent.append(inputs)
        data = [{"index": index, "embedding": [0.0] * 1023 + [1.0]} for index in range(len(inputs))]
        return 200, json.dumps({"data": data}).encode()

    job = stored_job(org, user, ("가" * 1_000_000).encode(), format="txt")
    embedder = VoyageEmbedder(api_key="test-key-not-a-secret", endpoint="https://embeddings.example.test", model="voyage-4", transport=stub)

    _, outcome = run(job, embedder)

    assert outcome == finalize.ACTIVATED
    assert [len(text) for batch in sent for text in batch] == [settings.EMBEDDING_TEXT_MAX_CHARS]
    assert all(sum(len(text) for text in batch) <= settings.EMBEDDING_BATCH_MAX_CHARS for batch in sent)
    assert Chunk.objects.get(index_job_id=job.id).text.startswith("가" * 1000)


# --- 리뷰 지적 4: 처리 중 문서가 지워지면 버전이 INDEXING으로 남지 않는다(두 경로 모두) ---


def test_a_document_deleted_while_its_job_runs_leaves_the_version_discarded_when_the_job_finishes(org, user, authority):
    job = stored_job(org, user, MARKDOWN)
    claim = queue.claim_next("워커-1")
    assert DocumentVersion.objects.get(pk=job.version_id).status == "INDEXING"

    def delete_during_parse(format_name, path, **options):
        services.delete_document(authority, job.document_id)
        return run_parse(format_name, path, **options)

    outcome = process_job(claim, FakeEmbedder(), parse=delete_during_parse)

    assert outcome == "DOCUMENT_DELETED"
    assert DocumentVersion.objects.get(pk=job.version_id).status == "DISCARDED"


def test_a_document_deleted_before_the_worker_looks_leaves_the_version_discarded_too(org, user, authority):
    job = stored_job(org, user, MARKDOWN)
    claim = queue.claim_next("워커-1")
    services.delete_document(authority, job.document_id)

    outcome = process_job(claim, FakeEmbedder())

    assert outcome == "DOCUMENT_DELETED"
    assert DocumentVersion.objects.get(pk=job.version_id).status == "DISCARDED"
