"""결과 파일(`--results-dir`)에서 정적 HTML 리포트를 다시 만든다(이슈 18). 외부 자원과 스크립트가 없는 한 파일이다. 검색 관문·설정 비교·생성 평가 결과가 있는 만큼만 절이 생긴다."""

from pathlib import Path

from django.core.management.base import BaseCommand

from evaluation import runner


class Command(BaseCommand):
    help = "Regenerate the static evaluation report (one HTML file) from the result files."

    def add_arguments(self, parser):
        parser.add_argument("--results-dir", default=str(runner.RESULTS_DEFAULT))
        parser.add_argument("--output", default=str(Path(runner.RESULTS_DEFAULT).parent / "report" / "index.html"))

    def handle(self, *args, **options):
        path = runner.render_report(options["results_dir"], options["output"])
        self.stdout.write(self.style.SUCCESS(f"리포트: {path}"))
