"""평가 세계(이슈 18): 시드 코퍼스를 실제 업로드·색인 경로(묶음 등록 -> 파일 접수 -> 워커 처리 -> 활성 전환)로 올린다. 같은 코드가 시드 명령과 평가 도구의 바탕이다."""

import pytest
from django.db.models import Count

from evaluation import corpus, world
from tests.evaluation_helpers import full_world, module_full_world  # noqa: F401
from library.documents.models import Chunk, ChunkBlock, ChunkEmbedding, Document, DocumentVersion, IndexJob
from library.embeddings.fake import FakeEmbedder
from search.api import allowed_documents
from search.scope import AccessScope

pytestmark = pytest.mark.django_db


@pytest.fixture
def loaded(full_world):
    return full_world


def test_every_corpus_document_ends_ready_with_an_active_index_and_chunks_with_embeddings(loaded):
    documents = Document.objects.all()

    assert documents.count() == len(corpus.documents()) == len(loaded.documents)
    for document in documents:
        assert document.lifecycle == "READY" and document.active_index_job_id and document.active_version_id
    chunk_counts = Chunk.objects.values("document_id").annotate(n=Count("id"))
    assert chunk_counts.count() == documents.count() and all(row["n"] >= 1 for row in chunk_counts)
    assert ChunkEmbedding.objects.filter(model_key=FakeEmbedder.model_key).count() == Chunk.objects.count()


def test_the_documents_came_through_the_upload_path_and_the_worker(loaded):
    assert set(DocumentVersion.objects.values_list("source", "status", "version_no")) == {("UPLOAD", "ACTIVE", 1)}
    jobs = IndexJob.objects.all()
    assert jobs.count() == len(loaded.documents)
    assert set(jobs.values_list("kind", "status", "parser_version")) == {("INITIAL", "READY", "kh-parse-1")}


def test_the_acl_sql_agrees_with_the_visibility_oracle_computed_from_the_manifest(loaded):
    by_id = {document.id: key for key, document in loaded.documents.items()}
    accounts = {
        "member-purchasing": ("saebom", ["구매팀"]),
        "demo-sales": ("saebom", ["영업팀"]),
        "demo-hanbit": ("hanbit", ["운영팀"]),
    }
    for username, (org_key, departments) in accounts.items():
        scope = AccessScope(org_id=loaded.organizations[org_key].id, user_id=loaded.users[username].id)

        seen = {by_id[document.id] for document in allowed_documents(scope)}

        assert seen == corpus.visible_keys(org_key, departments), username


def test_loading_the_same_corpus_again_changes_nothing(loaded):
    before = (Document.objects.count(), DocumentVersion.objects.count(), IndexJob.objects.count(), Chunk.objects.count())

    world.load_documents(loaded, FakeEmbedder())

    assert (Document.objects.count(), DocumentVersion.objects.count(), IndexJob.objects.count(), Chunk.objects.count()) == before


def test_a_smaller_chunk_size_makes_more_chunks_and_is_recorded_on_the_job(loaded):
    small = world.build_world(FakeEmbedder(), max_chars=200)  # 공유 세계(800)와 별개의 조직에 올라간다
    org_ids = [org.id for org in small.organizations.values()]
    spec = set(IndexJob.objects.filter(org_id__in=org_ids).values_list("chunk_spec__max_chars", flat=True))

    assert spec == {200}
    assert Chunk.objects.filter(org_id__in=org_ids).count() > Chunk.objects.filter(org_id__in=[o.id for o in loaded.organizations.values()]).count() * 1.5


def test_the_pdfs_are_indexed_per_page_and_the_text_files_by_line_locators(loaded):
    pdf = loaded.documents["purchase-manual"]
    chunks = Chunk.objects.filter(document=pdf, index_job_id=pdf.active_index_job_id).order_by("ordinal")

    pages = [ChunkBlock.objects.filter(chunk=chunk).order_by("block_index").first().locator["page"] for chunk in chunks]
    assert pages == sorted(set(pages)) == [1, 2, 3]
    txt = loaded.documents["meeting-room"]
    first = ChunkBlock.objects.filter(chunk__document=txt).order_by("chunk__ordinal", "block_index").first()
    assert first.locator["kind"] == "line"


def test_the_planner_statistics_are_refreshed_after_loading_so_searches_stay_fast(loaded):
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT reltuples FROM pg_class WHERE relname IN ('library_chunk', 'library_chunkembedding')")
        counts = [row[0] for row in cursor.fetchall()]

    assert counts and all(count >= Chunk.objects.count() * 0.9 for count in counts)  # 방금 쓴 청크 수가 통계에 반영돼 있다(없으면 -1이나 0이다)


def test_a_failed_index_job_is_reported_instead_of_leaving_a_half_loaded_corpus():
    from library.indexing.parse_runner import ParseFailed

    def failing(format_name, path, *, heartbeat=None):
        raise ParseFailed("PDF_CORRUPTED", "REPLACE_FILE", "시험용 실패")

    with pytest.raises(world.IndexingFailed, match="PDF_CORRUPTED"):
        world.build_world(FakeEmbedder(), parse=failing)


def test_documents_another_worker_is_still_indexing_are_awaited_until_the_timeout(monkeypatch):
    monkeypatch.setattr(world, "claim_scoped", lambda owner, document_ids: None)  # 이 프로세스는 아무것도 못 가져가고, 다른 워커가 처리 중인 상황
    sleeps = []

    with pytest.raises(world.IndexingTimeout):
        world.build_world(FakeEmbedder(), wait_seconds=3, sleep=lambda seconds: sleeps.append(seconds))

    assert sleeps and sum(sleeps) >= 3


def test_building_a_world_leaves_other_queued_index_jobs_alone():
    from tests.factories import make_org
    from tests.index_helpers import queued_job, requester

    other = make_org("다른 조직의 대기 작업")
    foreign = queued_job(other, requester(other))  # 평가 세계의 문서가 아닌 대기 작업(개발 DB에 쌓여 있을 수 있다)

    world.build_world(FakeEmbedder(), keys={"purchase-policy", "meeting-room"})

    foreign.refresh_from_db()
    assert foreign.status == "QUEUED" and foreign.attempt == 0 and foreign.lease_token is None


def test_reindexing_in_the_harness_also_leaves_other_queued_jobs_alone(loaded):
    from evaluation import pipeline_run
    from tests.factories import make_org
    from tests.index_helpers import queued_job, requester

    other = make_org("재색인 시험의 다른 조직")
    foreign = queued_job(other, requester(other))

    pipeline_run.reindex(loaded, ["purchase-policy"], FakeEmbedder())

    foreign.refresh_from_db()
    assert foreign.status == "QUEUED" and foreign.attempt == 0
