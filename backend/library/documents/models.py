"""문서, 열람 부서, 버전, 색인 작업, 청크, 청크 블록, 청크 임베딩(ERD 2.2, 3절).

문서(`Document.lifecycle`), 문서 버전(`DocumentVersion.status`), 작업(`IndexJob.status`)은 따로 움직인다(시스템 아키텍처 5.1).
`Document.active_*`가 검색 가능한 색인의 정본 포인터이고 `target_index_job_id`가 현재 목표다. 청크는 권한 열이 없고
`Chunk.index_job_id = Document.active_index_job_id`인 행만 검색된다(ERD 1절).

조직 격리 복합 FK, 활성·목표 포인터 FK, 로케이터 CHECK는 ORM이 만들지 못해 마이그레이션의 RunSQL이 만든다(ERD 3.1, 3.3).
모델의 단일 열 FK는 그 위에 더한 이중 장치다. 포인터 세 개와 `IndexJob.retry_of_job`은 순환 참조이거나 같은 표를 가리켜서
ORM 쪽 FK 제약은 두지 않고(db_constraint=False) 복합 FK에 맡긴다. 벡터 열(`ChunkEmbedding.embedding`)은 이슈 6이 더했다(OPEN-02).
"""

import uuid

from django.db import models
from django.db.models.functions import Now
from pgvector.django import VectorField

from library import embeddings
from library.folders.models import Folder, Visibility
from library.formats.names import FORMAT_NAMES
from library.upload_batch.models import UploadBatch
from organizations.models import Department, Organization, User


class Lifecycle(models.TextChoices):
    DRAFT = "DRAFT"  # 저장 전: 첫 저장 전이고 버전이 없다
    UPLOAD_PENDING = "UPLOAD_PENDING"  # 파일 대기: 묶음 등록이 만든 파일 자리
    READY = "READY"  # 버전과 작업이 생긴 문서


class Document(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, folder_id) -> Folder(org_id, id) NO ACTION: 문서가 남은 폴더는 물리 삭제되지 않는다.
    folder = models.ForeignKey(Folder, on_delete=models.PROTECT, related_name="documents")
    # 확장자를 포함한 표시 이름이다(새 name 열은 없다). 같은 폴더 안 중복을 허용한다. category 열은 없다(확장 D53).
    title = models.CharField(max_length=255)
    format = models.CharField(max_length=16)
    lifecycle = models.CharField(max_length=16, choices=Lifecycle.choices)
    # 묶음 등록으로 만든 문서만 가진다. (org_id, upload_batch_id) -> UploadBatch(org_id, id), NO ACTION.
    upload_batch = models.ForeignKey(UploadBatch, null=True, blank=True, on_delete=models.PROTECT, related_name="documents")
    visibility = models.CharField(max_length=16, choices=Visibility.choices, default=Visibility.ORG)
    active_version = models.ForeignKey(
        "DocumentVersion", null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_constraint=False
    )
    active_index_job = models.ForeignKey(
        "IndexJob", null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_constraint=False
    )
    target_index_job = models.ForeignKey(
        "IndexJob", null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_constraint=False
    )
    deleted_at = models.DateTimeField(null=True, blank=True)
    # (org_id, created_by_user_id) -> Membership 복합 FK(ERD 3.1 행위자).
    created_by_user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["org", "id"], name="document_org_id_uniq"),
            models.CheckConstraint(condition=models.Q(visibility__in=Visibility.values), name="document_visibility_valid"),
            models.CheckConstraint(condition=models.Q(lifecycle__in=Lifecycle.values), name="document_lifecycle_valid"),
            models.CheckConstraint(condition=models.Q(format__in=list(FORMAT_NAMES)), name="document_format_valid"),
            # 활성 버전과 활성 작업은 함께 비거나 함께 채운다.
            models.CheckConstraint(
                condition=models.Q(active_version__isnull=True, active_index_job__isnull=True)
                | models.Q(active_version__isnull=False, active_index_job__isnull=False),
                name="document_active_pair",
            ),
            # READY가 아닌 문서는 포인터를 가지지 않는다.
            models.CheckConstraint(
                condition=models.Q(lifecycle=Lifecycle.READY)
                | models.Q(active_version__isnull=True, active_index_job__isnull=True, target_index_job__isnull=True),
                name="document_pending_has_no_pointers",
            ),
        ]
        indexes = [
            models.Index(
                fields=["org", "-updated_at", "-id"], condition=models.Q(deleted_at__isnull=True), name="document_live_updated_idx"
            ),
            # 매일 정리용(저장 전 30일, 파일 대기 24시간)과 묶음 요약·취소용.
            models.Index(fields=["updated_at"], condition=models.Q(lifecycle=Lifecycle.DRAFT), name="document_draft_updated_idx"),
            models.Index(
                fields=["created_at"], condition=models.Q(lifecycle=Lifecycle.UPLOAD_PENDING), name="document_pending_created_idx"
            ),
            models.Index(
                fields=["upload_batch"], condition=models.Q(upload_batch__isnull=False), name="document_upload_batch_idx"
            ),
            # 소프트 삭제 문서의 물리 정리(이슈 11)가 쓴다.
            models.Index(fields=["deleted_at"], condition=models.Q(deleted_at__isnull=False), name="document_deleted_at_idx"),
        ]


class DocumentDepartment(models.Model):
    """`visibility = DEPARTMENTS`일 때 열람을 허용한 부서. 만들 때 폴더 기본값(FolderDepartment)을 한 번 복사한다."""

    pk = models.CompositePrimaryKey("org_id", "document_id", "department_id")
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    document = models.ForeignKey(Document, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT)


class VersionStatus(models.TextChoices):
    UPLOADED = "UPLOADED"
    VALIDATED = "VALIDATED"
    INDEXING = "INDEXING"
    ACTIVE = "ACTIVE"
    FAILED = "FAILED"
    SUPERSEDED = "SUPERSEDED"  # 활성이었다가 교체됨
    DISCARDED = "DISCARDED"  # 활성화 전에 목표에서 밀림


class VersionSource(models.TextChoices):
    UPLOAD = "UPLOAD"
    EDITOR = "EDITOR"


class DocumentVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, document_id) -> Document(org_id, id)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="versions")
    version_no = models.IntegerField()
    # 문서와 같은 값이다. 새 버전은 문서와 같은 형식만 받는다(확장 D54).
    format = models.CharField(max_length=16)
    source = models.CharField(max_length=16, choices=VersionSource.choices)
    status = models.CharField(max_length=16, choices=VersionStatus.choices)
    # 비공개 저장소 위치. 업로드 원본은 내용 주소다(library/documents/storage.py).
    storage_key = models.CharField(max_length=255)
    html_storage_key = models.CharField(max_length=255, null=True, blank=True)
    editor_source = models.JSONField(null=True, blank=True)
    sha256 = models.CharField(max_length=64)
    byte_size = models.BigIntegerField()
    unit_count = models.IntegerField(null=True, blank=True)
    # (org_id, uploaded_by_user_id) -> Membership 복합 FK(ERD 3.1 행위자).
    uploaded_by_user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    activated_at = models.DateTimeField(null=True, blank=True)
    failure_code = models.CharField(max_length=64, null=True, blank=True)

    class Meta:
        constraints = [
            # 복합 FK가 가리키는 유일 키(ERD 3.1): IndexJob(org_id, document_id, version_id) -> DocumentVersion(org_id, document_id, id)
            models.UniqueConstraint(fields=["org", "document", "id"], name="version_org_document_id_uniq"),
            models.UniqueConstraint(fields=["org", "document", "version_no"], name="version_document_no_uniq"),
            # 활성 버전은 문서마다 하나다(ERD 3.2). 정본 포인터는 Document.active_*이고 상태는 같은 트랜잭션에서 맞춘다.
            models.UniqueConstraint(
                fields=["document"], condition=models.Q(status=VersionStatus.ACTIVE), name="version_one_active_per_document"
            ),
            models.CheckConstraint(condition=models.Q(status__in=VersionStatus.values), name="version_status_valid"),
            models.CheckConstraint(condition=models.Q(source__in=VersionSource.values), name="version_source_valid"),
            models.CheckConstraint(condition=models.Q(format__in=list(FORMAT_NAMES)), name="version_format_valid"),
            models.CheckConstraint(
                condition=models.Q(source=VersionSource.EDITOR) | models.Q(editor_source__isnull=True),
                name="version_upload_no_editor_source",
            ),
            models.CheckConstraint(
                condition=models.Q(unit_count__isnull=True) | models.Q(unit_count__gte=0), name="version_unit_count_nonneg"
            ),
            models.CheckConstraint(condition=models.Q(version_no__gte=1), name="version_no_positive"),
            models.CheckConstraint(condition=models.Q(byte_size__gt=0), name="version_byte_size_positive"),
            models.CheckConstraint(
                condition=~models.Q(status=VersionStatus.FAILED) | models.Q(failure_code__isnull=False),
                name="version_failed_has_code",
            ),
            models.CheckConstraint(
                condition=~models.Q(status__in=[VersionStatus.ACTIVE, VersionStatus.SUPERSEDED])
                | models.Q(activated_at__isnull=False),
                name="version_activated_has_time",
            ),
        ]


class JobKind(models.TextChoices):
    INITIAL = "INITIAL"
    REPLACE = "REPLACE"
    RETRY = "RETRY"
    REINDEX = "REINDEX"


class JobStatus(models.TextChoices):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    READY = "READY"
    FAILED = "FAILED"


class IndexJob(models.Model):
    """색인 작업. 이 행이 곧 작업 큐다(OPEN-07). 가져가기·임대·활성 전환은 이슈 6이다. 이 이슈는 QUEUED 행을 만든다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="jobs")
    # (org_id, document_id, version_id) -> DocumentVersion(org_id, document_id, id)
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="jobs")
    kind = models.CharField(max_length=16, choices=JobKind.choices)
    # (org_id, document_id, retry_of_job_id) -> IndexJob(org_id, document_id, id)
    retry_of_job = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_constraint=False
    )
    status = models.CharField(max_length=16, choices=JobStatus.choices)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_owner = models.CharField(max_length=128, null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    attempt = models.IntegerField(default=0)
    parser_version = models.CharField(max_length=64, null=True, blank=True)
    chunk_spec = models.JSONField(null=True, blank=True)
    embedding_model = models.CharField(max_length=128, null=True, blank=True)
    failure_code = models.CharField(max_length=64, null=True, blank=True)
    # 정제된 공개 문구만 둔다. 정제 전 파서 오류는 접근이 제한된 운영 로그에만 둔다.
    failure_message = models.TextField(null=True, blank=True)
    next_action = models.CharField(max_length=32, null=True, blank=True)
    queued_at = models.DateTimeField(db_default=Now())
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # (org_id, requested_by_user_id) -> Membership 복합 FK(ERD 3.1 행위자).
    requested_by_user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["org", "document", "version", "id"], name="job_org_document_version_id_uniq"),
            models.UniqueConstraint(fields=["org", "document", "id"], name="job_org_document_id_uniq"),
            models.CheckConstraint(condition=models.Q(status__in=JobStatus.values), name="job_status_valid"),
            models.CheckConstraint(condition=models.Q(kind__in=JobKind.values), name="job_kind_valid"),
            models.CheckConstraint(
                condition=~models.Q(status=JobStatus.RUNNING)
                | models.Q(lease_token__isnull=False, lease_expires_at__isnull=False, started_at__isnull=False),
                name="job_running_has_lease",
            ),
            models.CheckConstraint(
                condition=~models.Q(status__in=[JobStatus.READY, JobStatus.FAILED]) | models.Q(finished_at__isnull=False),
                name="job_finished_has_time",
            ),
            models.CheckConstraint(
                condition=~models.Q(status=JobStatus.FAILED) | models.Q(failure_code__isnull=False), name="job_failed_has_code"
            ),
            models.CheckConstraint(
                condition=~models.Q(kind=JobKind.RETRY) | models.Q(retry_of_job__isnull=False), name="job_retry_has_origin"
            ),
            models.CheckConstraint(condition=models.Q(attempt__gte=0), name="job_attempt_nonneg"),
        ]
        indexes = [
            models.Index(fields=["org", "document", "-queued_at"], name="job_document_queued_idx"),
            models.Index(
                fields=["status", "queued_at"],
                condition=models.Q(status__in=[JobStatus.QUEUED, JobStatus.RUNNING]),
                name="job_open_queued_idx",
            ),
            models.Index(fields=["requested_by_user", "status", "lease_expires_at"], name="job_requester_lease_idx"),
        ]


class Chunk(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="+")
    # (org_id, document_id, version_id, index_job_id) -> IndexJob(org_id, document_id, version_id, id)
    index_job = models.ForeignKey(IndexJob, on_delete=models.PROTECT, related_name="chunks")
    ordinal = models.IntegerField()
    # pg_bigm 키워드 색인 대상(이슈 7). 블록 text를 이은 값이다. 권한 열은 없다.
    text = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["org", "id"], name="chunk_org_id_uniq"),
            models.UniqueConstraint(fields=["index_job", "ordinal"], name="chunk_job_ordinal_uniq"),
            models.CheckConstraint(condition=models.Q(ordinal__gte=0), name="chunk_ordinal_nonneg"),
            models.CheckConstraint(condition=~models.Q(text=""), name="chunk_text_nonempty"),
        ]
        indexes = [
            models.Index(fields=["org", "index_job"], name="chunk_org_job_idx"),
            # 키워드 검색 색인 chunk_text_bigm_idx(pg_bigm 2-gram, lower(text), 2음절도 씀)는 Django가 표현식 + 연산자 클래스를 못 써서
            # 마이그레이션 library/0006의 RunSQL이 만든다. 질의는 lower(text) LIKE lower(패턴)이라 대소문자를 가리지 않는다(OPEN-03).
        ]


class ChunkBlock(models.Model):
    pk = models.CompositePrimaryKey("chunk_id", "block_index")
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    chunk = models.ForeignKey(Chunk, on_delete=models.PROTECT, related_name="blocks")
    block_index = models.IntegerField()
    text = models.TextField()
    # 위치 종류 5개의 모양은 library/formats/locator.py가 정한다. kind 집합 CHECK는 마이그레이션이 그 조각을 쓴다.
    locator = models.JSONField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(block_index__gte=0), name="chunkblock_index_nonneg"),
            models.CheckConstraint(condition=~models.Q(text=""), name="chunkblock_text_nonempty"),
        ]


class ChunkEmbedding(models.Model):
    """청크당 벡터 하나(외부 임베딩 API 한 모델). model_key를 키에 남긴 것은 모델을 바꿀 때 새 벡터를 채운 뒤 전환하려는 것이다.

    벡터는 Voyage AI `voyage-4`의 1024차원이다(OPEN-02, 사용자 결정 2026-12-10). 길이 1로 정규화돼 오므로 코사인 = 내적이다.
    벡터 인덱스는 두지 않는다(정확 검색, OPEN-04).
    """

    pk = models.CompositePrimaryKey("chunk_id", "model_key")
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    chunk = models.ForeignKey(Chunk, on_delete=models.PROTECT, related_name="embeddings")
    model_key = models.CharField(max_length=128)
    embedding = VectorField(dimensions=embeddings.DIMENSIONS)
