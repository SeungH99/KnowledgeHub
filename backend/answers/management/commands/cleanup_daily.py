"""매일 정리 명령(시스템 아키텍처 8.1, 이슈 11). 호스트의 cron이나 systemd 타이머가 하루 한 번 부른다(README "매일 정리").

단계와 순서는 `answers/daily_cleanup.py`가 정한다. 단계마다 지운 개수를 한 줄씩 쓴다. 한 단계라도 실패하면 뒤 단계를 돌린 뒤 0이 아닌 종료 코드로 끝난다.
다른 실행이 일하는 중이면 아무것도 하지 않고 0으로 끝난다. 이 명령이 이전의 `cleanup_answers`를 대신한다.
"""

from django.core.management.base import BaseCommand, CommandError

from answers import daily_cleanup


class Command(BaseCommand):
    help = "Run the daily cleanup: expired rows, demo visits, revoked conversations, spend reservations, unsaved/waiting/deleted documents, folders, originals, idempotency records."

    def handle(self, *args, **options):
        result = daily_cleanup.run()
        if result.skipped:
            self.stdout.write("Another cleanup run is in progress; nothing done.")
            return
        for name, count in result.steps:
            skipped_items = result.item_failures.get(name)
            self.stdout.write(f"{name}: {count}" + (f" (failed items: {skipped_items})" if skipped_items else ""))
        if result.failed:
            raise CommandError("Cleanup steps failed: " + ", ".join(result.failed))
        self.stdout.write(self.style.SUCCESS("Cleanup finished."))
