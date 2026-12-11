"""매일 정리의 만료 기준 값(시스템 아키텍처 8.1, eng 3회차 D16·D21, 확장 D26·D31·D58)과 그 값이 기대는 인덱스."""

import pytest
from django.db import connection

from config import limits

pytestmark = pytest.mark.django_db


def test_the_expiry_windows_match_the_documented_values():
    assert limits.CLEANUP_DEMO_VISIT_IDLE_HOURS == 24  # D16: 마지막 활동 뒤 24시간
    assert limits.CLEANUP_REVOKED_CONVERSATION_DAYS == 30  # D21: 철회 뒤 30일
    assert limits.CLEANUP_DRAFT_DOCUMENT_DAYS == 30  # 확장 D26: 저장 전 문서
    assert limits.CLEANUP_CONFLICT_COPY_DAYS == 30  # 확장 D58: 충돌 사본
    assert limits.CLEANUP_UPLOAD_PENDING_HOURS == 24  # 확장 D31: 파일 대기


def test_the_provisional_values_exist_and_are_positive():
    for name in (
        "CLEANUP_BATCH_SIZE",
        "CLEANUP_SOFT_DELETED_DOCUMENT_GRACE_HOURS",
        "CLEANUP_ORPHAN_ORIGINAL_MIN_AGE_HOURS",
        "IDEMPOTENCY_RECORD_RETENTION_DAYS",
    ):
        assert getattr(limits, name) > 0, name


def _index_definitions(*tables):
    with connection.cursor() as cursor:
        cursor.execute("SELECT indexdef FROM pg_indexes WHERE tablename = ANY(%s)", [list(tables)])
        return " ".join(row[0] for row in cursor.fetchall())


def test_the_cleanup_scans_have_their_indexes():
    assert "(revoked_at) WHERE (revoked_at IS NOT NULL)" in _index_definitions("organizations_membership")
    assert "(last_active_at)" in _index_definitions("organizations_demovisit")
    assert "(deleted_at) WHERE (deleted_at IS NOT NULL)" in _index_definitions("library_document")
    assert "(created_at)" in _index_definitions("idempotency_idempotencyrecord")
