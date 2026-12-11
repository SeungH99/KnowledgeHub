"""매일 정리 명령의 질의 몫(시스템 아키텍처 8.1). 순서는 (1) 만료된 진행 중 표시 회수, (4) 고아 지출 예약 회수다.

죽은 프로세스의 진행 중 행은 `expires_at`이 지나면 지우고(그 사이에도 같은 사용자의 새 질의는 만료 행을 먼저 지우고 시작한다), 호출 중 프로세스가 죽어
정산되지 않은 예약은 `SpendReservation` -> `DailySpend` 순서로 잠가 푼다(정산과 같은 순서라 겹쳐도 예약이 두 번 풀리지 않는다, D19).
대화 삭제 정리(D7·D11·D16·D21)와 문서 탐색기 정리는 다른 이슈의 몫이고 이 명령은 질의 몫만 한다.
"""

from django.core.management.base import BaseCommand

from answers import inprogress, spend


class Command(BaseCommand):
    help = "Reclaim expired in-progress query rows and orphaned spend reservations."

    def handle(self, *args, **options):
        rows = inprogress.reclaim_expired()
        reservations = spend.reclaim_expired()
        self.stdout.write(self.style.SUCCESS(f"Reclaimed {rows} in-progress rows and {reservations} spend reservations."))
