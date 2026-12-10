"""문서·버전·작업·묶음·청크 모델과 DB 제약(ERD 2.2, 3.1~3.3). 모든 시험은 어느 제약이 막았는지 이름까지 확인한다."""

from contextlib import contextmanager

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from library.documents.models import (
    Chunk,
    ChunkBlock,
    ChunkEmbedding,
    Document,
    DocumentDepartment,
    DocumentVersion,
    IndexJob,
)
from library.folders.models import Folder
from library.upload_batch.models import UploadBatch
from tests.document_helpers import make_document, make_job, make_member_user, make_ready_document, make_version
from tests.factories import make_department, make_folder, make_org

pytestmark = pytest.mark.django_db


@contextmanager
def violates(constraint):
    """블록이 이름이 constraint인 DB 제약을 어겨 IntegrityError로 끝나야 한다."""
    with pytest.raises(IntegrityError) as caught:
        with transaction.atomic():
            yield
    assert caught.value.__cause__.diag.constraint_name == constraint


@pytest.fixture
def org():
    return make_org("가상조직 문서")


@pytest.fixture
def other_org():
    return make_org("다른 가상조직")


def test_document_has_no_category_column():
    assert "category" not in {field.name for field in Document._meta.get_fields()}


# --- 조직 격리 복합 FK(ERD 3.1) ---


def test_a_document_cannot_sit_in_another_organizations_folder(org, other_org):
    foreign_folder = make_folder(other_org)

    with violates("document_org_folder_fk"):
        make_document(org, foreign_folder)


def test_a_document_creator_must_be_a_member_of_the_same_organization(org, other_org):
    outsider = make_member_user(other_org)

    with violates("document_org_creator_membership_fk"):
        make_document(org, user=outsider)


def test_a_document_cannot_point_at_another_organizations_upload_batch(org, other_org):
    foreign_batch = UploadBatch.objects.create(org=other_org, created_by_user=make_member_user(other_org))

    with violates("document_org_batch_fk"):
        make_document(org, lifecycle="UPLOAD_PENDING", upload_batch=foreign_batch)


def test_a_batch_creator_must_be_a_member_of_the_same_organization(org, other_org):
    with violates("batch_org_creator_membership_fk"):
        UploadBatch.objects.create(org=org, created_by_user=make_member_user(other_org))


def test_document_departments_must_belong_to_the_same_organization(org, other_org):
    document = make_document(org, visibility="DEPARTMENTS")

    with violates("docdept_org_department_fk"):
        DocumentDepartment.objects.create(org=org, document=document, department=make_department(other_org))
    with violates("docdept_org_document_fk"):
        DocumentDepartment.objects.create(org=other_org, document=document, department=make_department(other_org))


def test_a_version_cannot_belong_to_a_document_of_another_organization(org, other_org):
    document = make_document(org)

    with violates("version_org_document_fk"):
        make_version(document, org=other_org)


def test_a_job_cannot_pair_a_version_with_a_different_document(org):
    document, other = make_document(org), make_document(org)
    version = make_version(other)

    with violates("job_org_version_fk"):
        make_job(version, document=document)


def test_a_chunk_must_match_the_document_and_version_of_its_job(org):
    document, version, job = make_ready_document(org)
    other_version = make_version(make_document(org))

    with violates("chunk_org_job_fk"):
        Chunk.objects.create(org=org, document=document, version=other_version, index_job=job, ordinal=0, text="가상 본문")


def test_chunk_blocks_and_embeddings_must_stay_in_the_chunks_organization(org, other_org):
    document, version, job = make_ready_document(org)
    chunk = Chunk.objects.create(org=org, document=document, version=version, index_job=job, ordinal=0, text="가상 본문")

    with violates("chunkblock_org_chunk_fk"):
        ChunkBlock.objects.create(org=other_org, chunk=chunk, block_index=0, text="본문", locator={"kind": "line", "start": 1, "end": 1})
    with violates("chunkemb_org_chunk_fk"):
        ChunkEmbedding.objects.create(org=other_org, chunk=chunk, model_key="가상-모델")


def test_a_folder_that_still_holds_a_document_cannot_be_physically_deleted(org):
    folder = make_folder(org)
    make_document(org, folder)

    with pytest.raises(IntegrityError), transaction.atomic():
        Folder.objects.filter(id=folder.id).delete()


# --- 활성·목표 포인터 ---


def test_the_active_pointer_cannot_name_a_job_of_another_document(org):
    document = make_document(org)
    _, other_version, other_job = make_ready_document(org)

    with violates("document_active_pointer_fk"):
        Document.objects.filter(pk=document.pk).update(
            active_version_id=other_version.id, active_index_job_id=other_job.id
        )


def test_the_active_pointer_cannot_pair_a_job_with_another_version_of_the_same_document(org):
    document, version, job = make_ready_document(org)
    second = make_version(document, version_no=2)

    with violates("document_active_pointer_fk"):
        Document.objects.filter(pk=document.pk).update(active_version_id=second.id)


def test_the_target_pointer_cannot_name_a_job_of_another_document(org):
    document = make_document(org)
    _, _, other_job = make_ready_document(org)

    with violates("document_target_pointer_fk"):
        Document.objects.filter(pk=document.pk).update(target_index_job_id=other_job.id)


def test_active_version_and_active_job_are_set_together_or_not_at_all(org):
    document = make_document(org)
    version = make_version(document)

    with violates("document_active_pair"):
        Document.objects.filter(pk=document.pk).update(active_version_id=version.id)


@pytest.mark.parametrize("lifecycle", ["DRAFT", "UPLOAD_PENDING"])
def test_a_document_that_is_not_ready_has_no_pointers(org, lifecycle):
    document = make_document(org, lifecycle="READY")
    version = make_version(document)
    job = make_job(version)

    with violates("document_pending_has_no_pointers"):
        Document.objects.filter(pk=document.pk).update(lifecycle=lifecycle, target_index_job_id=job.id)


# --- 값 CHECK(ERD 3.3) ---


@pytest.mark.parametrize(
    "field, value, constraint",
    [
        ("visibility", "PUBLIC", "document_visibility_valid"),
        ("lifecycle", "ARCHIVED", "document_lifecycle_valid"),
        ("format", "hwp", "document_format_valid"),
    ],
)
def test_document_enumerations_are_checked(org, field, value, constraint):
    with violates(constraint):
        make_document(org, **{field: value})


def test_every_registered_format_is_accepted_even_when_not_enabled(org):
    for name in ("pdf", "docx", "xlsx", "pptx", "md", "txt", "csv", "html"):
        make_document(org, format=name, title=f"가상.{name}")


@pytest.mark.parametrize(
    "fields, constraint",
    [
        ({"status": "DONE"}, "version_status_valid"),
        ({"source": "IMPORT"}, "version_source_valid"),
        ({"format": "hwp"}, "version_format_valid"),
        ({"editor_source": {"type": "doc"}}, "version_upload_no_editor_source"),
        ({"unit_count": -1}, "version_unit_count_nonneg"),
        ({"version_no": 0}, "version_no_positive"),
        ({"byte_size": 0}, "version_byte_size_positive"),
        ({"status": "FAILED"}, "version_failed_has_code"),
        ({"status": "ACTIVE"}, "version_activated_has_time"),
        ({"status": "SUPERSEDED"}, "version_activated_has_time"),
    ],
)
def test_version_row_checks(org, fields, constraint):
    document = make_document(org)

    with violates(constraint):
        make_version(document, **fields)


def test_an_editor_version_may_carry_editor_source(org):
    version = make_version(make_document(org), source="EDITOR", editor_source={"type": "doc"})

    assert version.editor_source == {"type": "doc"}


@pytest.mark.parametrize(
    "fields, constraint",
    [
        ({"status": "DONE"}, "job_status_valid"),
        ({"kind": "OTHER"}, "job_kind_valid"),
        ({"status": "RUNNING"}, "job_running_has_lease"),
        ({"status": "READY"}, "job_finished_has_time"),
        ({"status": "FAILED", "finished_at": timezone.now()}, "job_failed_has_code"),
        ({"kind": "RETRY"}, "job_retry_has_origin"),
        ({"attempt": -1}, "job_attempt_nonneg"),
    ],
)
def test_job_row_checks(org, fields, constraint):
    version = make_version(make_document(org))

    with violates(constraint):
        IndexJob.objects.create(
            **{"org": org, "document": version.document, "version": version, "kind": "INITIAL", "status": "QUEUED",
               "requested_by_user": version.uploaded_by_user, **fields}
        )


def test_a_retry_job_points_at_a_job_of_the_same_document(org):
    document = make_document(org)
    version = make_version(document)
    failed = make_job(version, status="FAILED")
    other_failed = make_job(make_version(make_document(org)), status="FAILED")

    retry = make_job(version, kind="RETRY", retry_of_job=failed)
    assert retry.retry_of_job_id == failed.id
    with violates("job_org_retry_of_fk"):
        make_job(version, kind="RETRY", retry_of_job=other_failed)


def test_a_job_requester_must_be_a_member_of_the_same_organization(org, other_org):
    version = make_version(make_document(org))

    with violates("job_org_requester_membership_fk"):
        make_job(version, user=make_member_user(other_org))


def test_a_version_uploader_must_be_a_member_of_the_same_organization(org, other_org):
    with violates("version_org_uploader_membership_fk"):
        make_version(make_document(org), user=make_member_user(other_org))


@pytest.mark.parametrize(
    "fields, constraint",
    [({"ordinal": -1}, "chunk_ordinal_nonneg"), ({"text": ""}, "chunk_text_nonempty")],
)
def test_chunk_row_checks(org, fields, constraint):
    document, version, job = make_ready_document(org)

    with violates(constraint):
        Chunk.objects.create(**{"org": org, "document": document, "version": version, "index_job": job, "ordinal": 0, "text": "본문", **fields})


@pytest.mark.parametrize(
    "fields, constraint",
    [
        ({"block_index": -1}, "chunkblock_index_nonneg"),
        ({"text": ""}, "chunkblock_text_nonempty"),
        ({"locator": {"kind": "paragraph"}}, "chunkblock_locator_kind_valid"),
        ({"locator": {}}, "chunkblock_locator_kind_valid"),
    ],
)
def test_chunk_block_row_checks(org, fields, constraint):
    document, version, job = make_ready_document(org)
    chunk = Chunk.objects.create(org=org, document=document, version=version, index_job=job, ordinal=0, text="가상 본문")

    with violates(constraint):
        ChunkBlock.objects.create(
            **{"org": org, "chunk": chunk, "block_index": 0, "text": "본문", "locator": {"kind": "line", "start": 1, "end": 2}, **fields}
        )


def test_every_locator_kind_is_accepted(org):
    from library.formats.locator import LOCATOR_KINDS

    document, version, job = make_ready_document(org)
    chunk = Chunk.objects.create(org=org, document=document, version=version, index_job=job, ordinal=0, text="가상 본문")
    for index, kind in enumerate(LOCATOR_KINDS):
        ChunkBlock.objects.create(org=org, chunk=chunk, block_index=index, text="본문", locator={"kind": kind})

    assert ChunkBlock.objects.filter(chunk=chunk).count() == len(LOCATOR_KINDS)


def test_an_upload_batch_status_is_checked_and_open_by_default(org):
    batch = UploadBatch.objects.create(org=org, created_by_user=make_member_user(org))
    assert batch.status == "OPEN"
    assert batch.skipped == []

    with violates("batch_status_valid"):
        UploadBatch.objects.create(org=org, created_by_user=batch.created_by_user, status="DONE")


# --- 유일 제약(ERD 3.2) ---


def test_a_document_has_at_most_one_active_version(org):
    document = make_document(org)
    make_version(document, status="ACTIVE", activated_at=timezone.now())

    with violates("version_one_active_per_document"):
        make_version(document, version_no=2, status="ACTIVE", activated_at=timezone.now())


def test_one_active_version_is_allowed_per_document_and_superseded_ones_do_not_count(org):
    document = make_document(org)
    make_version(document, status="SUPERSEDED", activated_at=timezone.now())
    make_version(document, version_no=2, status="SUPERSEDED", activated_at=timezone.now())
    make_version(document, version_no=3, status="ACTIVE", activated_at=timezone.now())
    other = make_document(org)
    make_version(other, status="ACTIVE", activated_at=timezone.now())

    assert DocumentVersion.objects.filter(status="ACTIVE").count() == 2


def test_version_numbers_are_unique_inside_a_document(org):
    document = make_document(org)
    make_version(document)

    with violates("version_document_no_uniq"):
        make_version(document)


def test_chunk_ordinals_are_unique_inside_a_job(org):
    document, version, job = make_ready_document(org)
    Chunk.objects.create(org=org, document=document, version=version, index_job=job, ordinal=0, text="가상 본문")

    with violates("chunk_job_ordinal_uniq"):
        Chunk.objects.create(org=org, document=document, version=version, index_job=job, ordinal=0, text="가상 본문 둘")


def test_a_chunk_has_one_embedding_per_model_key(org):
    document, version, job = make_ready_document(org)
    chunk = Chunk.objects.create(org=org, document=document, version=version, index_job=job, ordinal=0, text="가상 본문")
    ChunkEmbedding.objects.create(org=org, chunk=chunk, model_key="가상-모델")
    ChunkEmbedding.objects.create(org=org, chunk=chunk, model_key="다른-모델")

    with pytest.raises(IntegrityError), transaction.atomic():
        ChunkEmbedding.objects.create(org=org, chunk=chunk, model_key="가상-모델")


def test_the_batch_documents_back_reference_works(org):
    user = make_member_user(org)
    batch = UploadBatch.objects.create(org=org, created_by_user=user)
    document = make_document(org, user=user, lifecycle="UPLOAD_PENDING", upload_batch=batch)

    assert list(Document.objects.filter(upload_batch=batch)) == [document]


def test_a_vector_column_is_not_part_of_this_issue():
    # 벡터 열은 이슈 6(임베딩 공급자 확정 뒤, OPEN-02)이다. 이 이슈의 ChunkEmbedding은 키 열만 가진다.
    assert "embedding" not in {field.name for field in ChunkEmbedding._meta.get_fields()}


def test_deleting_a_document_with_versions_is_refused(org):
    document, _, _ = make_ready_document(org)

    with pytest.raises(IntegrityError), transaction.atomic():
        Document.objects.filter(pk=document.pk).delete()


# --- 인덱스와 마이그레이션 ---


def test_the_listing_and_cleanup_indexes_exist():
    with connection.cursor() as cursor:
        cursor.execute("SELECT indexdef FROM pg_indexes WHERE tablename IN ('library_document', 'library_indexjob')")
        definitions = " ".join(row[0] for row in cursor.fetchall())

    assert "(org_id, updated_at DESC, id DESC) WHERE (deleted_at IS NULL)" in definitions
    assert "WHERE ((lifecycle)::text = 'UPLOAD_PENDING'::text)" in definitions
    assert "(upload_batch_id) WHERE (upload_batch_id IS NOT NULL)" in definitions
    assert "(org_id, document_id, queued_at DESC)" in definitions


@pytest.mark.django_db(transaction=True)
def test_library_document_migration_reverses_and_reapplies():
    executor = MigrationExecutor(connection)
    executor.migrate([("library", "0002_folders")])
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('library_document'), to_regclass('library_uploadbatch')")
        assert cursor.fetchone() == (None, None)

    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())

    org = make_org("되돌리기 확인")
    assert make_document(org).id
