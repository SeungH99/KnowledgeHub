"""평가 세계(이슈 18): 시드 코퍼스를 실제 업로드·색인 경로(묶음 등록 -> 파일 접수 -> 워커 처리 -> 활성 전환)로 올린다. 같은 코드가 시드 명령과 평가 도구의 바탕이다."""

import pytest
from django.db.models import Count

from evaluation import corpus, world
from tests.evaluation_helpers import module_world, world as shared_world  # noqa: F401
from library.documents.models import Chunk, ChunkBlock, ChunkEmbedding, Document, DocumentVersion, IndexJob
from library.embeddings.fake import FakeEmbedder
from search.api import allowed_documents
from search.scope import AccessScope

pytestmark = pytest.mark.django_db


@pytest.fixture
def loaded(shared_world):
    return shared_world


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
