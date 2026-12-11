"""편집 임대(`EditLease`, 확장 D45). 문서당 하나이고 10분이며 토큰이 같은 자동 저장만 연장한다.

획득은 `INSERT ... ON CONFLICT (document_id) DO UPDATE ... WHERE 만료됐거나 같은 사용자`다. 0행이면 살아 있는 남의 임대다.
같은 사용자가 다시 시작해도 새 토큰을 받는다(앞 탭의 토큰이 죽어 두 탭이 함께 쓰지 못한다). 만료 시각은 DB 시계(`clock_timestamp()`)로 정한다.
잠금 순서는 Document(4) -> EditLease(5) -> EditorDraft(6)이다(시스템 아키텍처 6.1). 이 모듈은 5번의 행을 `INSERT`·`UPDATE`로 잡는다.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.db import connection
from django.db.models import BooleanField, DateTimeField, ExpressionWrapper, Func, Q

from library.editing.models import EditLease


@dataclass(frozen=True)
class Lease:
    token: uuid.UUID
    expires_at: datetime


_ACQUIRE_SQL = """
INSERT INTO library_editlease (document_id, org_id, user_id, token, expires_at)
VALUES (%(document)s, %(org)s, %(user)s, %(token)s, clock_timestamp() + make_interval(secs => %(seconds)s))
ON CONFLICT (document_id) DO UPDATE
SET user_id = EXCLUDED.user_id, token = EXCLUDED.token, expires_at = EXCLUDED.expires_at
WHERE library_editlease.expires_at <= clock_timestamp() OR library_editlease.user_id = EXCLUDED.user_id
RETURNING token, expires_at
"""

_EXTEND_SQL = """
UPDATE library_editlease
SET expires_at = clock_timestamp() + make_interval(secs => %(seconds)s)
WHERE document_id = %(document)s AND token = %(token)s AND user_id = %(user)s
RETURNING expires_at
"""


def acquire(document, user_id):
    """임대를 잡는다. 살아 있는 남의 임대가 있으면 None(읽기 전용으로 연다)이다. 호출하는 쪽이 Document 행을 잠가 둔 상태여야 한다."""
    with connection.cursor() as cursor:
        cursor.execute(
            _ACQUIRE_SQL,
            {
                "document": document.id,
                "org": document.org_id,
                "user": user_id,
                "token": uuid.uuid4(),
                "seconds": settings.EDIT_LEASE_SECONDS,
            },
        )
        row = cursor.fetchone()
    return Lease(token=row[0], expires_at=row[1]) if row else None


def extend(document_id, user_id, token):
    """토큰이 내 것일 때만 연장한다(`UPDATE ... WHERE token = 내 토큰`). 0행이면 None이다: 다른 사람이 편집 중이거나 임대를 잃은 것이다."""
    with connection.cursor() as cursor:
        cursor.execute(_EXTEND_SQL, {"document": document_id, "user": user_id, "token": token, "seconds": settings.EDIT_LEASE_SECONDS})
        row = cursor.fetchone()
    return row[0] if row else None


_CLAIM_SQL = """
INSERT INTO library_editlease (document_id, org_id, user_id, token, expires_at)
VALUES (%(document)s, %(org)s, %(user)s, %(token)s, clock_timestamp() + make_interval(secs => %(seconds)s))
ON CONFLICT (document_id) DO UPDATE
SET user_id = EXCLUDED.user_id, token = EXCLUDED.token, expires_at = EXCLUDED.expires_at
"""


class _ClockTimestamp(Func):
    """PostgreSQL clock_timestamp(): 트랜잭션이 길어도 지금 시각이다(`now()`는 트랜잭션 시작 시각)."""

    function = "clock_timestamp"
    output_field = DateTimeField()


def current(document_id, *, lock=False):
    """문서의 임대 행(없으면 None). 행에는 `alive`(DB 시계로 아직 만료 전인가)가 붙는다. lock이면 FOR UPDATE다."""
    queryset = (
        EditLease.objects.select_related("user")
        .annotate(alive=ExpressionWrapper(Q(expires_at__gt=_ClockTimestamp()), output_field=BooleanField()))
        .filter(document_id=document_id)
    )
    if lock:
        queryset = queryset.select_for_update(of=("self",))
    return queryset.first()


def live_holders(document_ids):
    """{문서 ID: 살아 있는(DB 시계로 만료 전) 임대를 쥔 사용자}. 문서 상세의 editing_by가 쓴다."""
    leases = (
        EditLease.objects.select_related("user")
        .annotate(alive=ExpressionWrapper(Q(expires_at__gt=_ClockTimestamp()), output_field=BooleanField()))
        .filter(document_id__in=list(document_ids), alive=True)
    )
    return {lease.document_id: lease.user for lease in leases}


def claim(document, user_id, token):
    """검증을 마친 [저장]이 임대를 내 것으로 확정한다: 행이 없으면 만들고, 있으면(만료된 남의 임대나 내 임대) 내 토큰과 10분으로 바꾼다.

    호출하는 쪽이 Document 행과 임대 행을 잠가 두고 "내 토큰이거나 비어 있음·만료"를 확인한 뒤에만 부른다(저장 뒤에도 같은 토큰으로 자동 저장을 이어 가려는 것).
    """
    with connection.cursor() as cursor:
        cursor.execute(
            _CLAIM_SQL,
            {"document": document.id, "org": document.org_id, "user": user_id, "token": token, "seconds": settings.EDIT_LEASE_SECONDS},
        )


def display_name(user):
    """임대를 쥔 사람의 표시용 이름. 이름이 없으면 사용자 이름이다(search/views.py의 display_name과 같은 규칙)."""
    return user.get_full_name() or user.username
