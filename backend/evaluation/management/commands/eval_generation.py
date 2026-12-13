"""생성 평가(이슈 18, 사용자가 진짜 Claude 키로 수동 실행). 호출 전에 계획 호출 수와 최악 비용을 출력하고 `--confirm-anthropic-calls` 없이는 아무것도 보내지 않는다.

검색은 녹화 벡터를 재생하므로 Voyage 호출이 없다. 결과(호출별 JSONL, 요약과 제안, 사람 점수표)는 `--results-dir`에 쓰고 이미 결과가 있으면 `--resume` 없이는 거절한다
(첫 전체 실행이 공개 수치이므로 덮어쓰지 않는다). 키는 설정에서만 읽고 출력하지 않는다. 앱의 일일 상한 로직은 바꾸지 않고 이 평가의 상한은 `--max-spend-usd`다.
"""

import argparse
import datetime
import json
import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from answers.providers.fake import FakeProvider
from evaluation import dataset, generation, record_plan, runner, world
from library.embeddings import recorded
from library.embeddings.fake import FakeEmbedder

CALLS_FILE = "generation_calls.jsonl"
SUMMARY_FILE = "generation_summary.json"
SHEET_FILE = "scoring_sheet.csv"
SECONDS_PER_CALL = (6, 15)  # 호출 한 번의 어림 시간(측정 전 가정)


class _Rollback(Exception):
    pass


def _positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("1 이상이어야 합니다")
    return value


def _usd(micro):
    return f"${micro / 1_000_000:.2f}"


class Command(BaseCommand):
    help = "Run the manual generation evaluation with real Claude (needs --confirm-anthropic-calls)."

    def add_arguments(self, parser):
        parser.add_argument("--stages", default="effort,full,sweep")
        parser.add_argument("--arms", default=",".join(generation.DEFAULT_ARMS))
        parser.add_argument("--full-arm", default="medium", help="full·sweep 단계의 효과 설정(현재 운영 설정은 medium)")
        parser.add_argument("--turns", default=",".join(str(t) for t in generation.DEFAULT_TURNS))
        parser.add_argument("--limit", type=_positive_int, default=None, help="단계마다 앞의 N건만(시험 삼아 돌릴 때)")
        parser.add_argument("--max-spend-usd", type=float, default=2.0, help="이 결과 디렉터리의 누적 지출 상한. --resume 때 앞선 실행이 쓴 금액(generation_calls.jsonl의 cost_micro 합)을 뺀 나머지만 쓴다")
        parser.add_argument("--confirm-anthropic-calls", action="store_true")
        parser.add_argument("--provider", choices=["anthropic", "fake"], default="anthropic", help="fake는 키 없이 같은 경로를 확인하는 로컬 증명용(결과는 공개 수치가 아니다)")
        parser.add_argument("--resume", action="store_true")
        parser.add_argument("--embedder", choices=["recorded", "fake"], default="recorded")
        parser.add_argument("--recorded-file", default=None)
        parser.add_argument("--results-dir", default=str(runner.RESULTS_DEFAULT))
        parser.add_argument("--budget-usd", type=float, default=100.0, help="전체 예산(개발·평가·임베딩 포함)")
        parser.add_argument("--reserved-usd", type=float, default=20.0, help="평가 외 몫(개발·임베딩 등, 가정)")
        parser.add_argument("--public-days", type=int, default=60, help="공개 기간(일, 미정이라 가정)")
        parser.add_argument("--sessions-per-day", type=int, default=10, help="하루 시연 세션 수(가정)")

    def handle(self, *args, **options):
        stages = tuple(s for s in options["stages"].split(",") if s)
        arms = tuple(a for a in options["arms"].split(",") if a)
        turns = tuple(int(t) for t in options["turns"].split(",") if t)
        for name in (*arms, options["full_arm"]):
            if name not in generation.ARMS:
                raise CommandError(f"알 수 없는 설정입니다: {name} (가능: {', '.join(generation.ARMS)})")
        fake = options["provider"] == "fake"
        confirm = options["confirm_anthropic_calls"] or fake  # 가짜 공급자는 호출이 없어 확인이 필요 없다
        if confirm and not fake and not settings.ANTHROPIC_API_KEY:
            raise CommandError("ANTHROPIC_API_KEY가 비어 있습니다(.env에 넣고 compose를 다시 올리세요). 호출하지 않았습니다.")
        results = Path(options["results_dir"])
        calls_path = results / CALLS_FILE
        if calls_path.exists() and not options["resume"] and confirm:
            raise CommandError(f"이미 결과가 있습니다({calls_path}). 이어서 하려면 --resume, 새로 하려면 --results-dir를 바꾸세요(첫 전체 실행이 공개 수치라 덮어쓰지 않습니다).")
        data = dataset.load()
        embedder, label = self._embedder(options, data)
        if fake:
            self.stdout.write("provider=fake: 가짜 공급자(로컬 증명용). 이 결과는 공개 수치가 아니다.\n")
            label += "; generation: fake (local proof)"
            factory = lambda arm: FakeProvider()  # noqa: E731
        else:
            factory = lambda arm: generation.make_anthropic_provider(arm)  # noqa: E731 (모듈 속성을 호출 때 찾아 시험이 바꿔 끼울 수 있다)
        plan = generation.build_plan(data, stages=stages, arms=arms, turns=turns, full_arm=options["full_arm"], limit=options["limit"])
        done = self._done(calls_path) if options["resume"] else set()
        todo = generation.remaining(plan, done)
        already = self._already_spent(calls_path) if options["resume"] else 0
        # 상한은 이 결과 디렉터리의 누적 값이다: 앞선 실행이 쓴 금액에서 시작하므로 --resume을 되풀이해도 합계가 상한을 넘지 않는다
        guard = generation.SpendGuard(cap_micro=round(options["max_spend_usd"] * 1_000_000), spent_micro=already)
        records, stopped = [], False
        try:
            with transaction.atomic():
                built = world.build_world(embedder, max_chars=settings.CHUNK_MAX_CHARS)
                estimate = self._estimate(built, data, embedder, todo)
                self._print_plan(plan, todo, estimate, options, already)
                if not confirm:
                    raise CommandError("확인하지 않아 호출하지 않았습니다. 진행하려면 --confirm-anthropic-calls 를 붙이세요(--max-spend-usd로 상한을 정합니다).")
                results.mkdir(parents=True, exist_ok=True)
                stopped = self._run(built, data, embedder, todo, guard, calls_path, factory)
                raise _Rollback
        except _Rollback:
            pass
        records = [json.loads(line) for line in calls_path.read_text(encoding="utf-8").splitlines() if line.strip()] if calls_path.exists() else []
        summary = generation.summarize(records)
        proposals = generation.propose(
            summary, budget_usd=options["budget_usd"], reserved_usd=options["reserved_usd"], public_days=options["public_days"], sessions_per_day=options["sessions_per_day"]
        ) if summary["calls"] else None
        payload = {
            "summary": summary,
            "proposals": proposals,
            "stopped_by_cap": stopped,
            "planned_calls": len(plan),
            "params": {"stages": stages, "arms": arms, "turns": turns, "full_arm": options["full_arm"], "max_spend_usd": options["max_spend_usd"], "limit": options["limit"]},
            "provenance": {"commit": os.getenv("KH_GIT_COMMIT") or "unknown", "date": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC"), "embedding": label, "generation_model": settings.GENERATION_MODEL, "command": "manage.py eval_generation"},
        }
        (results / SUMMARY_FILE).write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (results / SHEET_FILE).write_text(generation.scoring_sheet(records), encoding="utf-8", newline="\n")
        self.stdout.write(f"호출 {summary['calls']}회, 실제 지출 {_usd(summary['spent_micro'])}, 유효 인용·누출 {summary['leaks']}건, 모델 {summary['models']}\n")
        if stopped:
            self.stdout.write(self.style.WARNING(f"누적 지출 한도({options['max_spend_usd']} USD, 이미 쓴 금액 포함)에 닿아 멈췄습니다. 이어서 하려면 같은 결과 디렉터리에 누적 한도를 올려(예: 지금까지 쓴 금액 + 더 쓸 금액) --resume 으로 다시 실행하세요.\n"))
        self.stdout.write(f"결과: {results / CALLS_FILE}, {results / SUMMARY_FILE}, {results / SHEET_FILE}\n")

    def _embedder(self, options, data):
        if options["embedder"] == "fake":
            self.stdout.write("embedder=fake: 가짜 벡터(로컬 증명용). 이 결과는 공개 수치가 아니다.\n")
            return FakeEmbedder(), "fake (local proof)"
        path = Path(options["recorded_file"] or settings.EMBEDDING_RECORDED_FILE)
        try:
            embedder = recorded.RecordedEmbedder.load(path)
        except recorded.RecordedFileError as error:
            raise CommandError(f"NO RECORDED VECTORS YET: 녹화 벡터 파일이 필요합니다(record_embeddings 먼저): {error}") from None
        missing = embedder.missing(record_plan.build(data, (settings.CHUNK_MAX_CHARS,)).inputs())
        if missing:
            raise CommandError(f"re-record needed: 녹화 파일에 없는 입력 {len(missing)}개.")
        return embedder, f"{embedder.model_key}, 녹화 {embedder.recorded_at}"

    def _already_spent(self, path):
        """앞선 실행이 이 결과 디렉터리에 남긴 호출 비용의 합(마이크로 달러)."""
        if not path.exists():
            return 0
        return sum(json.loads(line)["cost_micro"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip())

    def _done(self, path):
        if not path.exists():
            return set()
        keys = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                keys.add(generation.PlannedCall(row["stage"], row["arm"], row["case_id"], row["turns"] if row["stage"] == "sweep" else None).key)
        return keys

    def _estimate(self, built, data, embedder, todo):
        """계획의 모든 호출을 가짜 공급자로 돌려 실제 요청의 글자 수를 얻고 최악·어림 비용을 합한다."""
        guard = generation.SpendGuard(cap_micro=10**15)
        worst = expected = 0
        by_stage = {}
        for call in todo:
            record = generation.execute(built, data, embedder, call, provider_factory=lambda arm: FakeProvider(), guard=guard)
            call_expected = record["input_chars"] * 2 + generation.EXPECTED_OUTPUT_TOKENS * 10
            worst += record["worst_case_micro"]
            expected += call_expected
            slot = by_stage.setdefault(call.stage, {"calls": 0, "worst_micro": 0, "expected_micro": 0})
            slot["calls"] += 1
            slot["worst_micro"] += record["worst_case_micro"]
            slot["expected_micro"] += call_expected
        return {"worst_micro": worst, "expected_micro": expected, "by_stage": by_stage}

    def _print_plan(self, plan, todo, estimate, options, already):
        low, high = SECONDS_PER_CALL
        self.stdout.write(f"계획 호출 {len(todo)}회(전체 계획 {len(plan)}회, 이미 끝난 {len(plan) - len(todo)}회), 모델 {settings.GENERATION_MODEL}\n")
        for stage, slot in estimate["by_stage"].items():
            self.stdout.write(f"  {stage}: {slot['calls']}회, 최악 {_usd(slot['worst_micro'])}, 어림 {_usd(slot['expected_micro'])}\n")
        self.stdout.write(
            f"최악 비용 합계 {_usd(estimate['worst_micro'])}(호출마다 글자 x 2 입력 토큰 + max_tokens {settings.GENERATION_MAX_TOKENS} 출력), "
            f"어림 비용 합계 {_usd(estimate['expected_micro'])}(입력 글자당 1토큰, 출력 {generation.EXPECTED_OUTPUT_TOKENS}토큰 가정, 측정값 아님)\n"
            f"지출 상한 --max-spend-usd {options['max_spend_usd']}(이 결과 디렉터리의 누적 상한): 이미 쓴 금액 {_usd(already)}, 남은 한도 {_usd(max(0, round(options['max_spend_usd'] * 1_000_000) - already))}. "
            f"호출 직전에 '누적 지출 + 그 호출의 최악 비용'이 상한을 넘으면 멈춥니다. "
            f"예상 시간 {len(todo) * low // 60}~{len(todo) * high // 60}분(호출당 {low}~{high}초 가정, 순차)\n"
        )

    def _run(self, built, data, embedder, todo, guard, calls_path, factory):
        stopped = False
        with calls_path.open("a", encoding="utf-8", newline="\n") as handle:
            for index, call in enumerate(todo, 1):
                try:
                    record = generation.execute(built, data, embedder, call, provider_factory=factory, guard=guard)
                except generation.SpendCapReached:
                    stopped = True
                    break
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                handle.flush()
                self.stdout.write(f"[{index}/{len(todo)}] {call.stage} {call.arm} {call.case_id} T={call.turns} -> {record['status']} ${record['cost_micro'] / 1_000_000:.4f} (누적 {_usd(guard.spent_micro)})\n")
        return stopped
