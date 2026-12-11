import uuid

from django.db import models
from django.db.models.functions import Now

from organizations.models import Organization, User

# 저장하는 결과 상태. ERP 원본은 200, 201, 409뿐이라 202 접수(업로드, 교체, 재색인, 재시도)가 저장되지 않는다(리뷰어 C-1).
STORED_STATUSES = (200, 201, 202, 409)


class IdempotencyRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    operation = models.CharField(max_length=64)
    # 폴더 만들기와 묶음 등록은 고정값 "collection", 새 문서 만들기는 폴더 UUID, 나머지는 문서·폴더·묶음·작업 UUID 문자열이다.
    target_key = models.CharField(max_length=64)
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    # 두 응답 열은 키를 선점한 트랜잭션 안에서만 함께 비어 있을 수 있다.
    response_status = models.PositiveSmallIntegerField(null=True)
    response_body = models.JSONField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["org", "user", "operation", "target_key", "key"],
                name="idempotency_scope_uniq",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(response_status__isnull=True, response_body__isnull=True)
                    # response_status가 NULL이면 IN이 NULL이 되어 CHECK가 통과하므로 isnull=False를 함께 둔다.
                    | models.Q(
                        response_status__isnull=False,
                        response_status__in=list(STORED_STATUSES),
                        response_body__isnull=False,
                    )
                ),
                name="idempotency_response_together",
            ),
        ]
        # 보존 기간이 지난 기록의 매일 정리(이슈 11)가 쓴다.
        indexes = [models.Index(fields=["created_at"], name="idempotency_created_at_idx")]
