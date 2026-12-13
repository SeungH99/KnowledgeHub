"""시드 코퍼스 명령(이슈 18, OP01): `seed_demo` 다음에 돌려 가상 문서를 실제 업로드·색인 경로로 올린다. 이미 올라간 문서는 건드리지 않아 몇 번 돌려도 같다."""

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from answers.providers.fake import FakeProvider
from conversations.subject import Subject
from library.documents.models import Chunk, Document, DocumentVersion, IndexJob
from organizations.models import Membership, User
from tests.query_helpers import result_of, run_query

pytestmark = pytest.mark.django_db

KEYS = "purchase-policy,purchase-manual,meeting-room,sales-incentive,hanbit-purchase"


@pytest.fixture
def demo_world(monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "test-only-seed-password-9137")
    call_command("seed_demo", stdout=StringIO())


def seed(*extra):
    out = StringIO()
    call_command("seed_corpus", "--keys", KEYS, *extra, stdout=out)
    return out.getvalue()


def test_without_the_demo_world_the_command_refuses():
    with pytest.raises(CommandError, match="seed_demo"):
        call_command("seed_corpus", stdout=StringIO())


def test_the_selected_documents_are_uploaded_indexed_and_scoped_like_the_manifest(demo_world):
    seed()

    documents = {d.title: d for d in Document.objects.filter(lifecycle="READY")}
    assert set(documents) == {"구매 규정.md", "구매 절차 매뉴얼.pdf", "회의실 이용 안내.txt", "영업 인센티브 지급 기준.md", "한빛유통 구매 규정.md"}
    assert all(d.active_index_job_id and Chunk.objects.filter(document=d).exists() for d in documents.values())
    sales = documents["영업 인센티브 지급 기준.md"]
    assert sales.visibility == "DEPARTMENTS" and list(sales.documentdepartment_set.values_list("department__name", flat=True)) == ["영업팀"]
    assert documents["한빛유통 구매 규정.md"].org.name == "한빛유통"
    assert documents["구매 규정.md"].folder.name == "구매"


def test_running_it_again_changes_nothing(demo_world):
    seed()
    before = (Document.objects.count(), DocumentVersion.objects.count(), IndexJob.objects.count(), Chunk.objects.count())

    out = seed()

    assert (Document.objects.count(), DocumentVersion.objects.count(), IndexJob.objects.count(), Chunk.objects.count()) == before
    assert "already" in out.lower() or "이미" in out


def test_op01_without_any_key_the_first_citation_has_a_location(demo_world, settings):
    seed()
    settings.GENERATION_BACKEND = "fake"
    settings.ANTHROPIC_API_KEY = ""
    member = User.objects.get(username="member-purchasing")
    membership = Membership.objects.get(user=member, org__name="새봄유통")

    _, events = run_query(Subject(membership.org_id, member.id, None), "구매팀장이 승인할 수 있는 발주 금액은 어느 범위인가요?", None)

    name, result = result_of(events)
    assert name == "result" and result["status"] == "answered"
    assert "구매 규정" in result["citations"][0]["location_label"]  # 첫 인용의 위치 라벨(청크의 첫 블록 위치)
    assert result["citations"][0]["document"]["title"] == "구매 규정.md"
