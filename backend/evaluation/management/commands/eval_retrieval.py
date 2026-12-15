"""검색 단계 평가(이슈 18). `--gate`는 CI가 PR마다 돌리는 관문이고 `--sweep`은 설정 비교(사용자 녹화 뒤 main 세션이 값을 정하는 근거)다.

녹화 벡터(`KH_EMBEDDING_RECORDED_FILE`, 기본 evaluation/recorded/embeddings.jsonl.gz)만 쓰고 외부 호출이 0회다. 비밀값이 필요 없다.
"""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from evaluation import dataset, record_plan, runner, sweep, world
from library.embeddings import recorded


class Command(BaseCommand):
    help = "Run the retrieval evaluation gate (--gate) or the settings comparison (--sweep) over recorded vectors."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--gate", action="store_true", help="CI 관문(기본)")
        mode.add_argument("--sweep", action="store_true", help="청크 크기·후보 수·RRF 상수·τ 비교")
        parser.add_argument("--recorded-file", default=None)
        parser.add_argument("--results-dir", default=str(runner.RESULTS_DEFAULT))
        parser.add_argument("--baseline", default=str(runner.BASELINE_DEFAULT))
        parser.add_argument("--write-record", action="store_true", help="관문이 통과하면 질의별 직전 기록을 쓴다")
        parser.add_argument("--force-record", action="store_true")
        parser.add_argument("--report", default=None, help="이 경로에 정적 HTML 리포트도 만든다")
        parser.add_argument("--commit", default=None)
        parser.add_argument("--diagnose-keywords", action="store_true", help="--gate와 함께: 질의별 낱말·낱말별 청크 수·정답 청크 순위 표(keyword_diagnosis.json·md)를 results-dir에 쓴다")
        parser.add_argument("--sizes", default=None, help="--sweep의 청크 크기(쉼표). 기본은 녹화 계획의 크기")

    def handle(self, *args, **options):
        if options["sweep"]:
            return self.handle_sweep(options)
        result = runner.run_gate(
            recorded_path=options["recorded_file"],
            results_dir=options["results_dir"],
            baseline_path=options["baseline"],
            write_record=options["write_record"],
            force_record=options["force_record"],
            diagnose_keywords=options["diagnose_keywords"],
            commit=options["commit"],
            out=self.stdout.write,
        )
        if options["report"]:
            self.stdout.write(f"리포트: {runner.render_report(options['results_dir'], options['report'])}\n")
        if result.exit_code:
            raise CommandError("검색 평가 관문이 실패했습니다." if result.evaluated else "녹화 벡터 파일이 평가에 쓸 수 없습니다(re-record needed).")

    def handle_sweep(self, options):
        path = Path(options["recorded_file"] or settings.EMBEDDING_RECORDED_FILE)
        try:
            embedder = recorded.RecordedEmbedder.load(path)
        except recorded.RecordedFileError as error:
            raise CommandError(f"녹화 벡터 파일이 필요합니다(re-record needed): {error}") from None
        data = dataset.load()
        sizes = tuple(int(part) for part in options["sizes"].split(",")) if options["sizes"] else record_plan.DEFAULT_SIZES
        missing = embedder.missing(record_plan.build(data, sizes).inputs())
        if missing:
            raise CommandError(f"re-record needed: 녹화 파일에 없는 입력 {len(missing)}개. python manage.py record_embeddings")
        result = sweep.run_sweep(data, embedder, sizes=sizes, build=lambda e, size: world.build_world(e, max_chars=size))
        out_dir = Path(options["results_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "retrieval_sweep.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (out_dir / "retrieval_sweep.md").write_text(sweep.markdown_table(result), encoding="utf-8")
        self.stdout.write(sweep.markdown_table(result))
        self.stdout.write(f"결과: {out_dir / 'retrieval_sweep.json'}, {out_dir / 'retrieval_sweep.md'}\n")
