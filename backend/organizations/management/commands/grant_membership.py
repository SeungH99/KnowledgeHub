from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from config.query_params import parse_uuid
from organizations.models import AdminScope, Department, DepartmentMembership, Membership, Organization, Role, User


class Command(BaseCommand):
    help = "Create a membership, bring a revoked one back, or change its role; optionally join departments."

    def add_arguments(self, parser):
        parser.add_argument("--org", required=True, help="Organization UUID")
        parser.add_argument("--user", required=True, help="Username")
        parser.add_argument("--role", required=True, help="One of " + ", ".join(Role.values))
        parser.add_argument("--department", action="append", default=[], help="Department name (repeatable)")

    @transaction.atomic
    def handle(self, *args, **options):
        org_id = parse_uuid(options["org"])
        if org_id is None:
            raise CommandError("--org must be a hyphenated UUID.")
        if options["role"] not in Role.values:
            raise CommandError(f"--role must be one of {', '.join(Role.values)}.")
        if not Organization.objects.filter(id=org_id).exists():
            raise CommandError("No such organization.")
        user = User.objects.filter(username=options["user"]).first()
        if user is None:
            raise CommandError("No such user.")
        departments = []
        for name in options["department"]:
            department = Department.objects.filter(org_id=org_id, name=name).first()
            if department is None:
                raise CommandError(f"No department named {name!r} in this organization.")
            departments.append(department)

        _, created = Membership.objects.get_or_create(
            org_id=org_id, user=user, defaults={"role": options["role"]}
        )
        if not created:
            Membership.objects.filter(org_id=org_id, user=user).update(role=options["role"], revoked_at=None)
        if options["role"] != Role.ADMIN:
            # 관리 범위는 ADMIN에게만 의미가 있다. 남겨 두면 나중에 다시 ADMIN이 될 때 옛 범위가 되살아난다.
            AdminScope.objects.filter(org_id=org_id, user=user).delete()
        for department in departments:
            DepartmentMembership.objects.get_or_create(org_id=org_id, department=department, user=user)
        self.stdout.write(self.style.SUCCESS("Membership created." if created else "Membership updated."))
