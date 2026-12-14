"""저장된 생성 평가 기록을 새 인용 대조 규칙으로 다시 채점한다(이슈 49). 네트워크도 DB도 쓰지 않는다. 기록 파일은 `eval_generation`이 쓴 `generation_calls.jsonl`이다."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from evaluation import rescore


class Command(BaseCommand):
    help = "Re-run citation verification offline over recorded generation calls (no API calls)."

    def add_arguments(self, parser):
        parser.add_argument("calls_file", help="generation_calls.jsonl 경로")
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--follow-up-only", action="store_true", help="후속 질문 기록만")
        group.add_argument("--exclude-follow-up", action="store_true", help="후속 질문이 아닌 기록만")
        parser.add_argument("--json", default=None, help="전체 결과를 이 경로에 JSON으로 쓴다")

    def handle(self, *args, **options):
        path = Path(options["calls_file"])
        if not path.is_file():
            raise CommandError(f"기록 파일이 없습니다: {path}")
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        follow_up = True if options["follow_up_only"] else False if options["exclude_follow_up"] else None
        summary = rescore.summarize(records, follow_up=follow_up)
        out = self.stdout.write
        out(f"기록 {summary['calls']}회, 기록상 인용 대조 실패 {summary['recorded_failed']}, 실패했던 호출 {summary['failed_before']}(현재 코드의 이전 규칙 기준), 통과로 바뀐 호출 {summary['flipped']}\n")
        out(f"통과로 바뀐 호출: {', '.join(summary['flipped_cases']) or '없음'}\n")
        out(f"새로 받아들인 조각 {len(summary['accepted_parts'])}개(최대 {summary['max_chars']}자):\n")
        for row in summary["accepted_parts"]:
            mark = "통과로 바뀜" if row["flips_call"] else "호출은 여전히 실패"
            out(f"- [{row['case_id']}] ({mark}) 커버리지 {row['coverage']:.2f}, {row['chars']}자{', 글자 그대로 요구(조각이나 문단에 부정·예외 표지)' if row['negation'] else ''}{f", 머리 {row['head']!r}" if row['head'] else ''}\n    조각: {row['text']!r}\n    인용 문단: {row['support']!r}\n")
        if options["json"]:
            Path(options["json"]).write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
