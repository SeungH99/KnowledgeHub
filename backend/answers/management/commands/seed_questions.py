"""가상 새봄유통의 시드 질문을 만든다(`seed_demo` 다음에 돌린다). 이미 있는 위치의 질문은 글만 맞추고 ID는 그대로라 몇 번 돌려도 같다.

질문은 모두 가상이고 가상 구매 규정·업무 매뉴얼 코퍼스를 가정한다. 배포 스모크는 이 중 하나를 질의해 `answered`를 확인한다(아키텍처 8.1).
"""

from django.core.management.base import BaseCommand, CommandError

from answers.models import SeedQuestion
from organizations.management.commands.seed_demo import ORGANIZATIONS
from organizations.models import Organization

QUESTIONS = (
    "발주 승인은 누가 하나요?",
    "구매 요청서는 어떤 순서로 처리되나요?",
    "신규 거래처를 등록하려면 어떤 서류가 필요한가요?",
    "출장비는 언제까지 정산해야 하나요?",
    "연차 휴가는 어떻게 신청하나요?",
)


class Command(BaseCommand):
    help = "Create the fictional seed questions for the demo organization (run seed_demo first)."

    def handle(self, *args, **options):
        org_id, _ = ORGANIZATIONS["saebom"]
        org = Organization.objects.filter(pk=org_id).first()
        if org is None:
            raise CommandError("Run seed_demo first: the demo organization does not exist.")
        for position, text in enumerate(QUESTIONS):
            SeedQuestion.objects.update_or_create(org=org, position=position, defaults={"text": text})
        self.stdout.write(self.style.SUCCESS(f"Seed questions are ready ({len(QUESTIONS)})."))
