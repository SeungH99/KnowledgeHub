"""질의 스모크 명령(`manage.py smoke_query`, 시스템 아키텍처 8.1 배포 스모크, OP01). 실제 HTTP 서버(live_server)에 로그인하고 질문해 SSE를 `result`까지 읽는다."""

import threading
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from answers.management.commands.smoke_query import SMOKE_TITLE
from library.documents.models import Document
from library.embeddings.fake import FakeEmbedder
from library.indexing.worker import Worker
from organizations.models import AdminScope, Role, ScopeType
from tests.api_client import PASSWORD
from tests.factories import make_membership, make_org, make_user
from tests.search_helpers import make_indexed_document

pytestmark = pytest.mark.django_db(transaction=True)

QUESTION = "발주 승인은 누가 하나요?"


@pytest.fixture
def stack(live_server, monkeypatch):
    org = make_org("가상조직")
    user = make_user("smoke-admin")
    make_membership(org, user, Role.ADMIN)
    AdminScope.objects.create(org=org, user=user, scope_type=ScopeType.ORG_ALL)
    make_indexed_document(org, texts=["구매 절차를 따른다.", "발주 승인은 구매팀장이 한다."])
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    return live_server, org


def smoke(live_server, *extra):
    out = StringIO()
    call_command("smoke_query", f"--base-url={live_server.url}", "--username=smoke-admin", "--skip-upload", f"--question={QUESTION}", *extra, stdout=out, skip_checks=False)
    return out.getvalue()


def test_it_logs_in_asks_and_reads_the_stream_in_order_to_an_answered_result_with_a_citation(stack):
    live_server, _ = stack

    output = smoke(live_server)

    lines = output.splitlines()
    kinds = [line.split("] ")[1].split()[0] for line in lines if line.startswith("[")]
    assert kinds[:5] == ["turn", "stage", "stage", "stage", "result"]
    assert "answered" in output and "citation" in output
    assert "OK" in lines[-1]


def test_it_fails_when_the_result_is_not_the_expected_status(stack, settings):
    live_server, _ = stack
    settings.GENERATION_ENABLED = False

    with pytest.raises(CommandError, match="evidence_only"):
        smoke(live_server)
    assert "evidence_only" in smoke(live_server, "--expect-status=evidence_only")


def test_it_fails_with_a_wrong_password(stack, monkeypatch):
    live_server, _ = stack
    monkeypatch.setenv("DEMO_PASSWORD", "wrong-password")

    with pytest.raises(CommandError, match="login"):
        smoke(live_server)


def test_it_refuses_to_run_without_a_password_in_the_environment(stack, monkeypatch):
    live_server, _ = stack
    monkeypatch.delenv("DEMO_PASSWORD")

    with pytest.raises(CommandError, match="DEMO_PASSWORD"):
        smoke(live_server)


def test_it_reports_an_unreachable_server_as_a_command_error_not_a_traceback(monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)

    with pytest.raises(CommandError, match="cannot reach"):
        call_command("smoke_query", "--base-url=http://127.0.0.1:9", "--skip-upload", stdout=StringIO(), skip_checks=False)


@pytest.fixture
def worker():
    """compose의 색인 워커 서비스 대신 같은 워커 반복을 스레드로 돈다(가짜 임베딩)."""
    from django.db import connections

    stop = threading.Event()

    def run():
        try:
            Worker("smoke-test-worker", FakeEmbedder(), poll_seconds=0.1).run(stop)
        finally:
            connections.close_all()

    thread = threading.Thread(target=run)
    thread.start()
    yield
    stop.set()
    thread.join(10)


def smoke_upload(live_server, *extra):
    out = StringIO()
    call_command(
        "smoke_query", f"--base-url={live_server.url}", "--username=smoke-admin", f"--question={QUESTION}", *extra, stdout=out, skip_checks=False
    )
    return out.getvalue()


def live_smoke_documents():
    return Document.objects.filter(title=SMOKE_TITLE, deleted_at__isnull=True)


def test_the_upload_run_answers_from_its_own_document_and_leaves_no_visible_smoke_document(stack, worker):
    live_server, _ = stack

    output = smoke_upload(live_server)

    assert "indexed" in output and "OK answered" in output
    assert Document.objects.filter(title=SMOKE_TITLE).count() == 1  # 올렸고
    assert not live_smoke_documents().exists()  # 끝나면 방문자에게 보이는 문서가 남지 않는다


def test_running_it_again_does_not_accumulate_smoke_documents(stack, worker):
    live_server, _ = stack

    smoke_upload(live_server)
    smoke_upload(live_server)

    assert not live_smoke_documents().exists()


def test_a_smoke_document_left_by_an_interrupted_earlier_run_is_removed_first(stack, worker):
    live_server, org = stack
    make_indexed_document(org, title=SMOKE_TITLE, format="md", texts=["남은 스모크 문단"])
    assert live_smoke_documents().count() == 1

    smoke_upload(live_server)

    assert not live_smoke_documents().exists()


def test_the_smoke_document_is_removed_even_when_the_result_is_not_the_expected_one(stack, worker, settings):
    live_server, _ = stack
    settings.GENERATION_ENABLED = False

    with pytest.raises(CommandError, match="evidence_only"):
        smoke_upload(live_server)

    assert not live_smoke_documents().exists()


def test_skip_upload_neither_uploads_nor_removes_anything(stack):
    live_server, org = stack
    make_indexed_document(org, title=SMOKE_TITLE, format="md", texts=["구매 절차를 따른다.", "발주 승인은 구매팀장이 한다."])

    smoke(live_server)

    assert live_smoke_documents().count() == 1
