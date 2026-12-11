"""질의 기록, 생성 호출, 지출, 진행 중 표시, 시드 질문(ERD 2.3, 3.1~3.3, 시스템 아키텍처 4.1·4.3·6절).

조직 격리 복합 FK(`(org_id, user_id)` -> `Membership`, `(org_id, query_record_id)` -> `QueryRecord`, `(org_id, demo_visit_id)` -> `DemoVisit`)는
ORM이 만들지 못해 마이그레이션의 RunSQL이 만든다. 그래서 ORM 쪽 단일 열 제약은 `db_constraint=False`다(대화 모델과 같은 방식).
`QueryRecord`에는 질문 원문이 없다. 질문 원문은 `Turn`에만 있다(OPEN-10). 금액은 마이크로 달러(1 USD = 1,000,000)의 정수다.
"""

import uuid

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models.functions import Now

from organizations.models import DemoVisit, Organization, User


class QueryStatus(models.TextChoices):
    ANSWERED = "ANSWERED"
    EVIDENCE_ONLY = "EVIDENCE_ONLY"
    WITHHELD = "WITHHELD"


class RetrievalPath(models.TextChoices):
    HYBRID = "HYBRID"
    VECTOR_BASELINE = "VECTOR_BASELINE"


class QueryRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, user_id) -> Membership NO ACTION(ERD 3.1 행위자).
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    request_id = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=QueryStatus.choices)
    # 실제로 조립해 모델에 보낸 청크 `sent[]` 가운데 응답 커밋 재판정을 통과한 것만이다(저장 턴에서 읽었지만 보내지 않은 ID, 철회된 ID는 넣지 않는다).
    used_chunk_ids = ArrayField(models.UUIDField(), default=list, blank=True)
    # 응답 커밋 재판정 쿼리를 실행한 시각.
    decided_at = models.DateTimeField()
    retrieval_path = models.CharField(max_length=16, choices=RetrievalPath.choices)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            # (org_id, id)는 GenerationCall과 Turn의 복합 FK가 가리키는 유일 키다(ERD 3.1).
            models.UniqueConstraint(fields=["org", "id"], name="queryrecord_org_id_uniq"),
            models.CheckConstraint(condition=models.Q(status__in=QueryStatus.values), name="queryrecord_status_valid"),
        ]
        indexes = [models.Index(fields=["org", "-decided_at", "-id"], name="queryrecord_decided_idx")]


class GenerationOutcome(models.TextChoices):
    OK = "OK"
    RATE_LIMITED = "RATE_LIMITED"
    TIMEOUT = "TIMEOUT"
    REFUSED = "REFUSED"
    TRUNCATED = "TRUNCATED"
    EMPTY = "EMPTY"
    INVALID_REQUEST = "INVALID_REQUEST"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    DISCARDED_PERMISSION_CHANGED = "DISCARDED_PERMISSION_CHANGED"
    CITATION_REJECTED = "CITATION_REJECTED"


class GenerationCall(models.Model):
    """Claude를 실제로 부른 호출 한 건. 호출하지 않은 경우(상한, 키 없음, 근거 부족)는 행을 만들지 않는다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, query_record_id) -> QueryRecord(org_id, id) NO ACTION.
    query_record = models.ForeignKey(
        QueryRecord, on_delete=models.DO_NOTHING, db_constraint=False, related_name="generation_calls"
    )
    requested_model = models.CharField(max_length=64)
    response_model = models.CharField(max_length=64, null=True, blank=True)
    outcome = models.CharField(max_length=32, choices=GenerationOutcome.choices)
    provider_response_id = models.CharField(max_length=128, null=True, blank=True)
    input_tokens = models.IntegerField(null=True, blank=True)
    output_tokens = models.IntegerField(null=True, blank=True)
    cost_reserved = models.BigIntegerField()
    cost_actual = models.BigIntegerField(null=True, blank=True)
    # 시연 방문 세션의 한도 키(방문 ID의 해시). 시연이 아니면 비운다(D8).
    session_ref = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(outcome__in=GenerationOutcome.values), name="generationcall_outcome_valid"),
            models.CheckConstraint(
                condition=models.Q(cost_reserved__gte=0)
                & (models.Q(cost_actual__isnull=True) | models.Q(cost_actual__gte=0))
                & (models.Q(input_tokens__isnull=True) | models.Q(input_tokens__gte=0))
                & (models.Q(output_tokens__isnull=True) | models.Q(output_tokens__gte=0)),
                name="generationcall_amounts_nonnegative",
            ),
        ]
        indexes = [models.Index(fields=["session_ref", "created_at"], name="generationcall_session_idx")]


class DailySpend(models.Model):
    """앱 일일 지출 상한의 예약·정산 행. 서비스 전체 날짜(UTC)별 한 행이다(OPEN-11)."""

    usage_date = models.DateField(primary_key=True)
    reserved_amount = models.BigIntegerField(default=0)  # 아직 정산되지 않은 예약의 합
    settled_amount = models.BigIntegerField(default=0)  # 실제 비용의 합

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(reserved_amount__gte=0) & models.Q(settled_amount__gte=0), name="dailyspend_nonnegative"
            )
        ]


class SpendReservation(models.Model):
    """요청 1회의 지출 예약(Outside #9). 정산이나 회수 명령이 지운다. `process_key`는 진행 중 처리를 가리킨다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    usage_date = models.ForeignKey(DailySpend, on_delete=models.PROTECT, db_column="usage_date")
    amount = models.BigIntegerField()
    reserved_at = models.DateTimeField(db_default=Now())
    process_key = models.UUIDField(unique=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="spendreservation_amount_positive")]
        indexes = [models.Index(fields=["reserved_at"], name="spendreservation_reserved_idx")]


class InProgressQuery(models.Model):
    """진행 중 생성 표시(Outside #1, D8, D13). 스트림 전에 삽입하고 처리 스레드 `finally`가 지운다. 죽은 프로세스의 행은 만료로 회수한다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, user_id) -> Membership NO ACTION.
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    # 체험 계정이면 채운다. (org_id, demo_visit_id) -> DemoVisit NO ACTION: 진행 중 행이 있으면 방문을 못 지운다(D16).
    demo_visit = models.ForeignKey(
        DemoVisit, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, related_name="+"
    )
    client_ip = models.GenericIPAddressField(null=True, blank=True)  # 시연 IP당 1건 집계용
    started_at = models.DateTimeField(db_default=Now())
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            # 진행 중 생성 1건: 일반 계정은 사용자당, 체험 계정은 방문 세션당(D8). 시연 IP당 1건(D13).
            models.UniqueConstraint(fields=["user"], condition=models.Q(demo_visit__isnull=True), name="inprogress_user_uniq"),
            models.UniqueConstraint(
                fields=["demo_visit"], condition=models.Q(demo_visit__isnull=False), name="inprogress_visit_uniq"
            ),
            models.UniqueConstraint(
                fields=["client_ip"], condition=models.Q(demo_visit__isnull=False), name="inprogress_demo_ip_uniq"
            ),
        ]
        indexes = [models.Index(fields=["expires_at"], name="inprogress_expires_idx")]


class SeedQuestion(models.Model):
    """가상 시드 질문(첫 화면 제안, 스모크). 조직마다 있다."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    text = models.CharField(max_length=500)
    position = models.IntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["org", "position"], name="seedquestion_org_position_uniq")]
