"""UploadBatch(ERD 2.2, 확장 D31·D61·D65). 묶음 등록 요청이 한 트랜잭션으로 만들고 `Document.upload_batch_id`가 이 행을 가리킨다.

`status`의 값은 OPEN과 CANCELLED 둘이다(ERD는 CANCELLED만 확정하고 나머지를 TBD로 뒀다). 폴더별 완료·진행·실패 수와 파일별 단계는
묶음에 딸린 문서와 작업에서 계산하므로 완료·실패 같은 값을 저장하지 않는다. 조직 격리 복합 FK는 마이그레이션의 RunSQL이 만든다.
"""

import uuid

from django.db import models
from django.db.models.functions import Now

from organizations.models import Organization, User


class BatchStatus(models.TextChoices):
    OPEN = "OPEN"
    CANCELLED = "CANCELLED"


class UploadBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, created_by_user_id) -> Membership 복합 FK(ERD 3.1 행위자).
    created_by_user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=16, choices=BatchStatus.choices, default=BatchStatus.OPEN)
    # 건너뛴 파일: [{"relative_path": ..., "reason": "FILE_UNSUPPORTED_TYPE" | "FILE_TOO_LARGE"}]. 새로고침 뒤 요약 복구에 쓴다.
    skipped = models.JSONField(default=list)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            # (org_id, id)는 Document의 복합 FK가 가리키는 유일 키다(ERD 3.1).
            models.UniqueConstraint(fields=["org", "id"], name="batch_org_id_uniq"),
            models.CheckConstraint(condition=models.Q(status__in=BatchStatus.values), name="batch_status_valid"),
        ]
        indexes = [models.Index(fields=["created_at"], name="batch_created_at_idx")]
