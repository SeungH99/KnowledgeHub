"""EditLease와 EditorDraft(ERD 2.2, 3절, 확장 D45·D58·D64).

`EditLease`는 문서당 하나(PK `document_id`)인 편집 임대다. 10분이고 토큰이 같은 자동 저장만 연장한다. `Document`에는 임대 열이 없어서
색인 워커가 같은 행을 잠그며 기다리지 않는다(확장 D45). `EditorDraft`는 사용자·문서당 일반 임시 저장 하나와 충돌 사본 하나다.
자동 저장은 임시 저장만 쓰고 [저장]이 새 `DocumentVersion`을 만든다. 임시 저장은 색인하지 않는다.

조직 격리 복합 FK(문서와 기준 버전을 같은 조직·같은 문서로 묶는다, 문서가 물리 삭제되면 함께 지운다)는 ORM이 만들지 못해
마이그레이션의 RunSQL이 만든다(ERD 3.1). 모델의 단일 열 FK는 그 위에 더한 이중 장치다.
"""

import uuid

from django.db import models
from django.db.models.functions import Now

from library.documents.models import Document, DocumentVersion
from organizations.models import Organization, User


class DraftKind(models.TextChoices):
    DRAFT = "DRAFT"  # 일반 임시 저장(자동 저장이 쓴다)
    CONFLICT_COPY = "CONFLICT_COPY"  # 저장 충돌 때 보존한 내 내용(사용자·문서당 1개, 30일 뒤 매일 정리가 지운다)


class EditLease(models.Model):
    # (org_id, document_id) -> Document(org_id, id) ON DELETE CASCADE(마이그레이션). 임대는 이력이 아니라 작업본이다.
    document = models.OneToOneField(Document, primary_key=True, on_delete=models.CASCADE, related_name="edit_lease")
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, user_id) -> Membership 복합 FK(ERD 3.1 행위자).
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    token = models.UUIDField()
    expires_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["expires_at"], name="editlease_expires_at_idx")]


class EditorDraft(models.Model):
    # API의 draft_id다.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="editor_drafts")
    # (org_id, user_id) -> Membership 복합 FK(ERD 3.1 행위자).
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    # 첫 저장 전 문서는 비운다. (org_id, document_id, base_version_id) -> DocumentVersion(org_id, document_id, id), NULL이면 검사하지 않는다.
    base_version = models.ForeignKey(DocumentVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    # 마크다운·텍스트·HTML은 원문 문자열을 JSON 문자열 값으로, 서식·표·슬라이드 편집기는 편집기 JSON을 담는다.
    content = models.JSONField()
    kind = models.CharField(max_length=16, choices=DraftKind.choices, default=DraftKind.DRAFT)
    schema_version = models.IntegerField()
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["document", "user", "kind"], name="editordraft_document_user_kind_uniq"),
            models.CheckConstraint(condition=models.Q(kind__in=DraftKind.values), name="editordraft_kind_valid"),
            models.CheckConstraint(condition=models.Q(schema_version__gte=1), name="editordraft_schema_version_positive"),
        ]
        # 30일 지난 충돌 사본 정리(이슈 11)가 쓴다.
        indexes = [models.Index(fields=["updated_at"], name="editordraft_updated_at_idx")]
