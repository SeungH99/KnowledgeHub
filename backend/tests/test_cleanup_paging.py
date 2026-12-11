"""매일 정리의 후보 페이징(리뷰 6): 이미 본 행을 배열로 넘기지 않고 (정렬 시각, id) 키셋으로 읽는다. 지우지 못한 행에서 맴돌지 않는다."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from conversations import cleanup as conversation_cleanup
from library.cleanup import documents, drafts
from library.documents.models import Document
from organizations.models import DemoVisit, Role
from tests.conversation_helpers import make_member, make_visit
from tests.document_helpers import make_member_user
from tests.editing_helpers import make_new_document
from tests.factories import make_org
from tests.test_cleanup_documents import deleted_document

pytestmark = pytest.mark.django_db


def ago(**kwargs):
    return timezone.now() - timedelta(**kwargs)


def no_skip_array(queries):
    return [query["sql"] for query in queries if "<> ALL" in query["sql"] or "ALL(" in query["sql"]]


def test_idle_visits_are_read_by_keyset_and_a_visit_that_stays_does_not_block_the_later_ones(settings, monkeypatch):
    settings.CLEANUP_BATCH_SIZE = 1
    org = make_org("페이징 조직")
    visits = []
    for hours in (60, 50, 40):
        user, _ = make_member(org, Role.DEMO)
        visit = make_visit(org, user)
        DemoVisit.objects.filter(pk=visit.pk).update(last_active_at=ago(hours=hours))
        visits.append(visit)
    real = conversation_cleanup._purge_visit
    monkeypatch.setattr(conversation_cleanup, "_purge_visit", lambda visit_id, cutoff: 0 if visit_id == visits[0].id else real(visit_id, cutoff))

    with CaptureQueriesContext(connection) as queries:
        deleted = conversation_cleanup.purge_idle_demo_visits()

    assert deleted == 2  # 첫 방문은 지워지지 않았지만 뒤의 둘은 지나간다
    assert DemoVisit.objects.filter(pk=visits[0].pk).exists()
    assert no_skip_array(queries) == []


def test_unsaved_documents_are_read_by_keyset_and_a_document_that_stays_does_not_block_the_later_ones(settings, monkeypatch):
    settings.CLEANUP_BATCH_SIZE = 1
    org = make_org("페이징 조직")
    user = make_member_user(org)
    documents_made = []
    for days in (60, 50, 40):
        document = make_new_document(org, user)
        Document.objects.filter(pk=document.pk).update(updated_at=ago(days=days))
        documents_made.append(document)
    real = drafts._purge_unsaved
    monkeypatch.setattr(drafts, "_purge_unsaved", lambda document_id, cutoff, now: False if document_id == documents_made[0].id else real(document_id, cutoff, now))

    with CaptureQueriesContext(connection) as queries:
        deleted = drafts.purge_stale_unsaved_documents()

    assert deleted == 2
    assert Document.objects.filter(pk=documents_made[0].pk).exists()
    assert no_skip_array(queries) == []


def test_soft_deleted_documents_are_read_by_keyset_and_a_document_that_stays_does_not_block_the_later_ones(settings, monkeypatch):
    settings.CLEANUP_BATCH_SIZE = 1
    org = make_org("페이징 조직")
    user = make_member_user(org)
    made = [deleted_document(org, user, hours, texts=("본문",))[0] for hours in (90, 80, 70)]
    real = documents._purge_one
    monkeypatch.setattr(documents, "_purge_one", lambda document_id, cutoff, now: False if document_id == made[0].id else real(document_id, cutoff, now))

    with CaptureQueriesContext(connection) as queries:
        purged = documents.purge_soft_deleted_documents()

    assert purged == 2
    assert Document.objects.filter(pk=made[0].pk).exists()
    assert no_skip_array(queries) == []
