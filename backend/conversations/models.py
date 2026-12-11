"""대화, 턴, 질문별 범위(ERD 2.5, 3.1~3.3).

조직 격리 복합 FK와 연쇄 삭제(방문 -> 대화 -> 턴 -> 질문별 범위)는 ORM이 만들지 못해 마이그레이션의 RunSQL이 만든다(ERD 3.1).
그래서 연쇄 삭제가 걸린 FK는 ORM 쪽 단일 열 제약을 두지 않고(db_constraint=False, DO_NOTHING) DB의 복합 FK에 맡긴다.
단일 열 제약을 남기면 SQL로 지우는 쪽(방문 정리, 대화 삭제)이 그 제약에 막힌다.
`TurnScope.folder_id`는 FK가 없는 uuid다. 폴더가 물리 정리된 뒤에도 그 턴이 "범위를 지정한 질문"으로 남게 하려는 것이고
폴더 이름 사본은 저장하지 않는다(확장 D56).
"""

import uuid

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models.functions import Now

from conversations.subject import ConversationManager
from organizations.models import DemoVisit, Organization, User


class Conversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, user_id) -> Membership 복합 FK NO ACTION(ERD 3.1 행위자).
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    # 체험 계정이면 채운다. (org_id, demo_visit_id) -> DemoVisit(org_id, id) ON DELETE CASCADE: 방문 정리가 대화와 턴을 지운다(D16).
    demo_visit = models.ForeignKey(
        DemoVisit, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, related_name="+"
    )
    # 첫 질문의 앞부분(모델 호출 없음, DR25).
    title = models.CharField(max_length=200)
    created_at = models.DateTimeField(db_default=Now())
    # 목록 정렬 기준. 턴을 더할 때 올린다.
    updated_at = models.DateTimeField(db_default=Now())

    # 사용자 요청은 주체 범위 매니저(`objects.for_subject`)만 거친다. 범위 없는 조회는 예외다(Outside #3).
    objects = ConversationManager()
    # 범위 없는 조회(정리 명령, 시험 데이터)만 쓴다.
    unscoped = models.Manager()

    class Meta:
        # 검증(full_clean의 유일 제약 검사), dumpdata 같은 프레임워크 경로는 기본 매니저를 쓴다. 범위 매니저를 기본으로 두면 이 경로가 모두 깨진다.
        default_manager_name = "unscoped"
        constraints = [
            # (org_id, id)는 Turn의 복합 FK가 가리키는 유일 키다(ERD 3.1).
            models.UniqueConstraint(fields=["org", "id"], name="conversation_org_id_uniq"),
        ]
        indexes = [
            # 목록(커서 페이지): 주체별 updated_at 내림차순(ERD 6절).
            models.Index(fields=["org", "user", "-updated_at", "-id"], name="conversation_list_idx"),
        ]


class TurnStatus(models.TextChoices):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class ResultStatus(models.TextChoices):
    ANSWERED = "answered"
    EVIDENCE_ONLY = "evidence_only"
    WITHHELD = "withheld"


class Turn(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # (org_id, conversation_id) -> Conversation(org_id, id) ON DELETE CASCADE: 대화 삭제가 턴을 지운다(D4).
    conversation = models.ForeignKey(
        Conversation, on_delete=models.DO_NOTHING, db_constraint=False, related_name="turns"
    )
    position = models.IntegerField()
    status = models.CharField(max_length=16, choices=TurnStatus.choices)
    question = models.TextField()
    result_status = models.CharField(max_length=16, choices=ResultStatus.choices, null=True, blank=True)
    reason = models.CharField(max_length=64, null=True, blank=True)
    message = models.TextField(null=True, blank=True)
    # 블록 텍스트와 블록별 인용 번호 [{"text": ..., "citation_ids": ["c1"]}].
    answer_blocks = models.JSONField(null=True, blank=True)
    # 인용 순서의 청크 ID. FK가 아니라 배열이다(청크가 지워져도 턴이 남는다).
    cited_chunk_ids = ArrayField(models.UUIDField(), default=list, blank=True)
    # 인용마다 문서명·버전·위치(locator)·근거 문단 사본(D3, 확장 D43). evidence_only의 근거 발췌도 여기에 있다.
    citation_snapshots = models.JSONField(default=list, blank=True)
    # 모델에 보낸 청크(`sent[]`) 가운데 응답 커밋 재판정을 통과한 것. 다시 열 때 재판정 대상이다(아키텍처 3.4). 같은 값이 `QueryRecord.used_chunk_ids`에 있다.
    used_chunk_ids = ArrayField(models.UUIDField(), default=list, blank=True)
    # 응답 커밋 뒤 채운다. (org_id, query_record_id) -> QueryRecord(org_id, id) 복합 FK는 마이그레이션 0004의 RunSQL이다(ERD 3.1).
    query_record_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            # (org_id, id)는 TurnScope의 복합 FK가 가리키는 유일 키다(ERD 3.1).
            models.UniqueConstraint(fields=["org", "id"], name="turn_org_id_uniq"),
            models.UniqueConstraint(fields=["conversation", "position"], name="turn_conversation_position_uniq"),
            models.CheckConstraint(condition=models.Q(status__in=TurnStatus.values), name="turn_status_valid"),
            models.CheckConstraint(condition=models.Q(position__gte=0), name="turn_position_nonnegative"),
            models.CheckConstraint(condition=~models.Q(question=""), name="turn_question_nonempty"),
            models.CheckConstraint(
                condition=models.Q(result_status__isnull=True) | models.Q(result_status__in=ResultStatus.values),
                name="turn_result_status_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(status=TurnStatus.DONE) | models.Q(result_status__isnull=False),
                name="turn_done_has_result_status",
            ),
        ]


class TurnScope(models.Model):
    """질문별 범위 스냅숏. 폴더 범위를 지정한 질문에만 행이 있다(Turn당 최대 1행)."""

    # (org_id, turn_id) -> Turn(org_id, id) ON DELETE CASCADE.
    turn = models.OneToOneField(
        Turn, primary_key=True, on_delete=models.DO_NOTHING, db_constraint=False, related_name="scope_row"
    )
    org = models.ForeignKey(Organization, on_delete=models.PROTECT)
    # FK 없음. 폴더 ID만 저장하고 이름 사본은 두지 않는다(확장 D56).
    folder_id = models.UUIDField()
