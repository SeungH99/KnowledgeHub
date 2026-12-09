from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from config.query_params import parse_uuid
from organizations.models import Membership


class Command(BaseCommand):
    help = "Revoke a user's membership in an organization (fills revoked_at, keeps the row)."

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="Organization UUID")
        parser.add_argument("--user", required=True, help="Username")

    def handle(self, *args, **options):
        org_id = parse_uuid(options["org"])
        if org_id is None:
            raise CommandError("--org must be a hyphenated UUID.")
        updated = Membership.objects.filter(
            org_id=org_id, user__username=options["user"], is_active=True
        ).update(revoked_at=timezone.now())
        if updated:
            self.stdout.write(self.style.SUCCESS("Membership revoked."))
            return
        # 이미 철회된 멤버십은 처음 철회한 시각을 지키고 성공으로 끝낸다. 아예 없으면 오류다.
        if not Membership.objects.filter(org_id=org_id, user__username=options["user"]).exists():
            raise CommandError("No such membership.")
        self.stdout.write("Membership was already revoked.")
