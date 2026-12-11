"""질의 스모크 명령(`manage.py smoke_query`, 시스템 아키텍처 8.1 배포 스모크, OP01). 실제 HTTP 서버(live_server)에 로그인하고 질문해 SSE를 `result`까지 읽는다."""

import os
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from organizations.models import Role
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
