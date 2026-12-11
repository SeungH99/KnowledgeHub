"""시드 질문 시드 명령(`manage.py seed_questions`): 가상 새봄유통에 시드 질문을 만든다. 몇 번 돌려도 같다."""

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from answers.models import SeedQuestion
from organizations.management.commands.seed_demo import ORGANIZATIONS
from organizations.models import Organization
from tests.factories import make_org

pytestmark = pytest.mark.django_db

SAEBOM_ID, SAEBOM_NAME = ORGANIZATIONS["saebom"]


def seed():
    out = StringIO()
    call_command("seed_questions", stdout=out)
    return out.getvalue()


def test_it_needs_the_seeded_organization_and_creates_nothing_without_it():
    make_org("다른조직")

    with pytest.raises(CommandError, match="seed_demo"):
        seed()

    assert SeedQuestion.objects.count() == 0


def test_it_creates_ordered_questions_for_the_fictional_company_only():
    Organization.objects.create(id=SAEBOM_ID, name=SAEBOM_NAME)
    other = make_org("다른조직")

    seed()

    questions = list(SeedQuestion.objects.filter(org_id=SAEBOM_ID).order_by("position"))
    assert len(questions) >= 3
    assert [question.position for question in questions] == list(range(len(questions)))
    assert all(question.text.strip() and len(question.text) <= 500 for question in questions)
    assert not SeedQuestion.objects.filter(org=other).exists()


def test_running_it_twice_keeps_the_same_rows():
    Organization.objects.create(id=SAEBOM_ID, name=SAEBOM_NAME)
    seed()
    before = list(SeedQuestion.objects.order_by("position").values_list("id", "text"))

    seed()

    assert list(SeedQuestion.objects.order_by("position").values_list("id", "text")) == before
