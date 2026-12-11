"""대화의 주체 `(org, user, visit)`와 범위 매니저(시스템 아키텍처 2절·3.3, API 명세서 4.1절, Outside #3).

대화 조회는 주체를 받는 범위 매니저 한 곳만 거친다. 남의 대화, 다른 조직의 대화, 다른 시연 방문 세션의 대화는 이 조건에서 빠지므로
목록에 없고 열기·삭제는 같은 404다. 범위 없는 조회(`Conversation.objects.all()` 등)는 예외를 낸다. 범위가 없어도 되는 곳(색인 워커 같은
후속 정리 명령)은 모델의 `unscoped` 매니저를 명시해서 쓴다.
"""

from dataclasses import dataclass
from uuid import UUID

from django.db import models


class UnscopedConversationQuery(RuntimeError):
    """주체 없이 대화를 조회했다. `for_subject(subject)`를 거치거나, 범위가 필요 없는 곳이면 `unscoped`를 쓴다."""


@dataclass(frozen=True)
class Subject:
    """대화를 읽고 쓰는 사람. `visit_id`는 체험 계정(DEMO)의 방문 세션이고 그 밖의 계정은 None이다."""

    org_id: UUID
    user_id: int
    visit_id: UUID | None = None


class ConversationManager(models.Manager):
    def get_queryset(self):
        raise UnscopedConversationQuery("대화 조회는 Conversation.objects.for_subject(subject)를 거쳐야 합니다.")

    def for_subject(self, subject):
        # 방문 세션이 없는 주체는 `demo_visit_id IS NULL`인 대화만, 있는 주체는 그 방문의 대화만 본다.
        return models.QuerySet(self.model, using=self._db).filter(
            org_id=subject.org_id, user_id=subject.user_id, demo_visit_id=subject.visit_id
        )

    def create_for_subject(self, subject, **fields):
        """주체의 새 대화(첫 질문). 조직·사용자·방문은 주체에서 온다."""
        return models.QuerySet(self.model, using=self._db).create(
            org_id=subject.org_id, user_id=subject.user_id, demo_visit_id=subject.visit_id, **fields
        )
