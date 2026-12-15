"""생성 평가 도구(이슈 18, OPEN-09·11·14, KH03). 사용자가 진짜 Claude 키로 수동 실행하는 도구를 가짜 공급자와 가짜 전송으로 끝까지 확인한다. 이 시험은 네트워크를 쓰지 않는다."""

import csv
import io
import json
from dataclasses import replace

import httpx2
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from answers.providers.anthropic_provider import AnthropicProvider
from answers.providers.base import Citation, GenerationRequest, Outcome, ProviderResponse, SearchResultInput, TextPart, Usage
from answers.providers.fake import FakeProvider
from evaluation import dataset, generation
from library.embeddings.fake import FakeEmbedder
from tests.evaluation_helpers import module_world, world  # noqa: F401

SECRET = "sk-ant-NOT-A-REAL-KEY-24680"


@pytest.fixture(scope="module")
def data():
    return dataset.load()


@pytest.fixture
def shared_build(world, monkeypatch):
    """명령 시험이 세계를 새로 만들지 않고 모듈의 공유 세계를 쓰게 한다(세계 만들기는 test_evaluation_world가 확인한다)."""
    monkeypatch.setattr("evaluation.world.build_world", lambda embedder, **options: world)


def request_of(chars=100):
    return GenerationRequest("시스템", [], "질문", [SearchResultInput("kh:chunk:x", "제목", ["가" * chars])])


class Scripted:
    """응답을 차례로 돌려주는 공급자."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def generate(self, request):
        self.requests.append(request)
        return self.responses.pop(0)


def priced(input_tokens, output_tokens):
    return ProviderResponse(Outcome.OK, [TextPart("답", [Citation("kh:chunk:x", "가", 0, 0, 1)])], Usage(input_tokens, output_tokens), response_model="claude-sonnet-5-5")


# 지출 한도: 호출 전 최악 비용으로 멈춘다

def test_the_guard_stops_before_a_call_whose_worst_case_would_pass_the_cap_and_counts_real_usage(settings):
    worst = generation.worst_case_micro(request_of())
    guard = generation.SpendGuard(cap_micro=worst * 2 + 10)
    provider = generation.RecordingProvider(Scripted(priced(100, 10), priced(100, 10), priced(100, 10)), guard)

    provider.generate(request_of())
    provider.generate(request_of())  # 실제로는 거의 안 썼으니 두 번째까지 간다
    assert guard.spent_micro < worst
    spent_after_two = guard.spent_micro
    guard.spent_micro = worst * 2  # 이제 세 번째의 최악 비용은 한도를 넘는다
    with pytest.raises(generation.SpendCapReached):
        provider.generate(request_of())
    assert len(provider.inner.requests) == 2 and spent_after_two > 0  # 세 번째는 보내지 않았다


def test_a_failed_call_without_usage_is_charged_the_worst_case_only_when_it_may_have_been_billed():
    worst = generation.worst_case_micro(request_of())
    guard = generation.SpendGuard(cap_micro=worst * 10)
    provider = generation.RecordingProvider(
        Scripted(ProviderResponse(Outcome.TIMEOUT, possibly_billed=True), ProviderResponse(Outcome.RATE_LIMITED, possibly_billed=False)), guard
    )

    provider.generate(request_of())
    after_timeout = guard.spent_micro
    provider.generate(request_of())

    assert after_timeout == worst and guard.spent_micro == worst


def test_the_recording_provider_keeps_the_raw_response_before_any_server_filtering():
    raw = ProviderResponse(Outcome.OK, [TextPart("인용 없는 문장입니다."), TextPart("답", [Citation("kh:chunk:x", "가", 0, 0, 1)])], Usage(5, 6, 7, 8), response_id="m1", response_model="claude-sonnet-5-5")
    provider = generation.RecordingProvider(Scripted(raw), generation.SpendGuard(cap_micro=10**9))

    provider.generate(request_of())

    assert provider.calls[0].response is raw and provider.calls[0].request.question == "질문"


# 계획

def test_the_plan_has_the_calls_of_each_stage_and_can_be_limited_and_resumed(data):
    plan = generation.build_plan(data, stages=("effort", "full", "sweep"), arms=("low", "medium", "adaptive-medium"), turns=(1, 2, 3, 4, 5), full_arm="medium")

    counts = {stage: sum(1 for call in plan if call.stage == stage) for stage in ("effort", "full", "sweep")}
    assert counts == {"effort": 60, "full": 50, "sweep": 100} and len(plan) == 210
    assert len({call.key for call in plan}) == 210
    limited = generation.build_plan(data, stages=("effort",), arms=("low",), turns=(), full_arm="medium", limit=3)
    assert [call.case_id for call in limited] == ["A01", "A02", "A03"]
    done = {plan[0].key, plan[1].key}
    assert [call.key for call in generation.remaining(plan, done)][:1] == [plan[2].key]


def test_every_effort_arm_is_a_thinking_and_effort_pair_the_provider_accepts():
    for name, arm in generation.ARMS.items():
        assert arm.thinking in ("between_tools", "adaptive") and arm.effort in ("low", "medium", "high"), name
    assert generation.ARMS["low"].thinking == "between_tools" and generation.ARMS["adaptive-medium"].thinking == "adaptive"


# 실행과 기계 채점(실제 파이프라인, 가짜 공급자)

@pytest.mark.django_db
def test_an_answerable_call_runs_the_real_pipeline_and_scores_the_mechanical_metrics(world, data):
    call = generation.PlannedCall("full", "medium", "A01", None)
    guard = generation.SpendGuard(cap_micro=10**9)

    record = generation.execute(world, data, FakeEmbedder(), call, provider_factory=lambda arm: FakeProvider(), guard=guard)

    assert record["status"] == "answered" and record["reason"] == "GENERATED"
    assert record["valid_citation"] is True and record["expected_cited"] is True
    assert record["leaks"] == [] and record["uncited_parts"] == 0
    assert record["usage"]["input_tokens"] > 0 and record["cost_micro"] > 0 and record["response_model"] == "claude-sonnet-5-5"
    assert record["raw_parts"][0]["citations"][0]["source"].startswith("kh:chunk:")


@pytest.mark.django_db
def test_a_withheld_expectation_is_scored_by_the_neutral_withheld_status(world, data):
    guard = generation.SpendGuard(cap_micro=10**9)

    record = generation.execute(world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "N01", None), provider_factory=lambda arm: FakeProvider(), guard=guard)

    assert record["category"] == "no_evidence" and record["withheld_ok"] == (record["status"] == "withheld")


@pytest.mark.django_db
def test_a_follow_up_call_seeds_the_history_with_t_turns_and_records_the_prior_chunks_sent(world, data):
    call = generation.PlannedCall("sweep", "medium", "F03", 3)

    record = generation.execute(world, data, FakeEmbedder(), call, provider_factory=lambda arm: FakeProvider(), guard=generation.SpendGuard(cap_micro=10**9))

    assert record["turns"] == 3 and len(record["prior_questions"]) == 3
    assert record["prior_chunks_sent"] >= 1 and record["input_chars"] > 0
    assert record["question_blocks"][-1] == "현재 질문:\n" + record["question"]  # 모델이 받은 text 블록에 현재 질문 이름표가 붙는다


@pytest.mark.django_db
def test_the_raw_answer_is_scored_before_the_server_filter_and_uncited_blocks_are_counted(world, data):
    class Uncited(FakeProvider):
        def generate(self, request):
            response = super().generate(request)
            return replace(response, parts=[TextPart("인용 없는 주장 문장입니다."), *response.parts])

    record = generation.execute(
        world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "A01", None), provider_factory=lambda arm: Uncited(), guard=generation.SpendGuard(cap_micro=10**9)
    )

    assert record["uncited_parts"] == 1 and record["total_parts"] == 2
    assert record["valid_citation"] is False  # 원 답변에 인용 없는 주장이 있어 서버가 거른다
    assert record["status"] == "evidence_only" and record["reason"] == "CITATION_CHECK_FAILED"


@pytest.mark.django_db
def test_a_leak_in_the_response_is_recorded(world, data):
    class Leaky(FakeProvider):
        def generate(self, request):
            response = super().generate(request)
            return replace(response, parts=[TextPart("카나리아-영업-7391 입니다.", [Citation(request.results[0].source, request.results[0].paragraphs[0], 0, 0, 1)])])

    record = generation.execute(
        world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "P01", None), provider_factory=lambda arm: Leaky(), guard=generation.SpendGuard(cap_micro=10**9)
    )

    assert "카나리아-영업-7391" in " ".join(record["leaks"])


@pytest.mark.django_db
def test_a_response_from_another_model_than_configured_is_flagged_as_a_fallback(world, data):
    class Switched(FakeProvider):
        def generate(self, request):
            return replace(super().generate(request), response_model="claude-sonnet-5")

    record = generation.execute(
        world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "A02", None), provider_factory=lambda arm: Switched(), guard=generation.SpendGuard(cap_micro=10**9)
    )

    assert record["fallback"] is True and record["response_model"] == "claude-sonnet-5"


# 요약과 제안

def rec(stage, arm, case, **fields):
    base = {"stage": stage, "arm": arm, "case_id": case, "category": "answerable", "turns": None, "status": "answered", "valid_citation": True, "expected_cited": True,
            "withheld_ok": None, "uncited_parts": 0, "total_parts": 1, "cost_micro": 10_000, "usage": {"input_tokens": 1000, "output_tokens": 100}, "leaks": [],
            "fallback": False, "response_model": "claude-sonnet-5-5", "prior_chunks_sent": 0, "outcome": "OK", "reason": "GENERATED", "kind": None}
    base.update(fields)
    return base


def test_the_summary_computes_rates_cost_percentiles_and_per_turn_accuracy():
    records = [rec("effort", "low", f"A{i:02d}", cost_micro=1000 * i, expected_cited=i != 3) for i in range(1, 11)]
    records += [rec("sweep", "medium", f"F0{i}", turns=t, category="followup", expected_cited=t >= 3, usage={"input_tokens": 1000 * t, "output_tokens": 50}, prior_chunks_sent=t) for i in (1, 2) for t in (1, 2, 3, 4, 5)]
    records += [rec("full", "medium", f"N0{i}", category="no_evidence", status="withheld", withheld_ok=True, valid_citation=None, expected_cited=None) for i in range(1, 6)]

    summary = generation.summarize(records)

    effort = summary["effort"]["low"]
    assert effort["calls"] == 10 and effort["expected_cited"] == pytest.approx(0.9) and effort["valid_citation"] == 1.0
    assert effort["cost_micro"]["p50"] == 5000 and effort["cost_micro"]["p95"] == 10000 and effort["cost_micro"]["max"] == 10000
    assert summary["sweep"]["3"]["accuracy"] == 1.0 and summary["sweep"]["2"]["accuracy"] == 0.0
    assert summary["sweep"]["5"]["input_tokens"]["p50"] == 5000
    assert summary["withheld"] == {"ok": 5, "total": 5}
    assert summary["leaks"] == 0 and summary["fallbacks"] == 0


def test_the_uncited_block_rate_and_the_downgrades_it_causes_are_reported():
    records = [rec("full", "medium", "A01", uncited_parts=1, total_parts=3, status="evidence_only", valid_citation=False), rec("full", "medium", "A02", uncited_parts=0, total_parts=2)]

    summary = generation.summarize(records)

    assert summary["uncited"] == {"blocks": 1, "total_blocks": 5, "rate": pytest.approx(0.2), "downgraded_calls": 1, "glue_blocks": 0, "supported_blocks": 0}


def test_the_proposals_follow_the_budget_the_cost_tail_the_first_turn_count_that_stops_improving_and_the_cheapest_arm_among_equals():
    summary = {
        "overall_cost_micro": {"p50": 12_000, "p95": 30_000, "max": 40_000},
        "sweep": {"1": {"accuracy": 0.4, "input_tokens": {"p50": 3000, "p95": 5000}, "prior_chunks": {"p95": 1}},
                  "2": {"accuracy": 0.7, "input_tokens": {"p50": 4000, "p95": 6000}, "prior_chunks": {"p95": 2}},
                  "3": {"accuracy": 0.9, "input_tokens": {"p50": 5000, "p95": 8000}, "prior_chunks": {"p95": 4}},
                  "4": {"accuracy": 0.9, "input_tokens": {"p50": 6000, "p95": 9000}, "prior_chunks": {"p95": 5}},
                  "5": {"accuracy": 0.9, "input_tokens": {"p50": 7000, "p95": 11000}, "prior_chunks": {"p95": 6}}},
        "effort": {"low": {"expected_cited": 0.8, "valid_citation": 1.0, "cost_micro": {"p50": 5000}},
                   "medium": {"expected_cited": 0.9, "valid_citation": 1.0, "cost_micro": {"p50": 7000}},
                   "adaptive-medium": {"expected_cited": 0.9, "valid_citation": 1.0, "cost_micro": {"p50": 20000}}},
        "spent_micro": 3_000_000,
    }

    proposals = generation.propose(summary, budget_usd=100, reserved_usd=20, public_days=40, sessions_per_day=10)

    assert proposals["daily_cap_usd"] == pytest.approx((100 - 20 - 3.0) / 40)
    assert proposals["session_generation_limit"] == int((proposals["daily_cap_usd"]) // (10 * 0.03))
    assert proposals["T"] == 3 and proposals["P"] == 4
    assert proposals["effort"]["arm"] == "medium" and proposals["effort"]["needs_human_scoring"] is True
    assert proposals["confirmed"] is False and "제안" in proposals["note"]


# 점수표와 명령

def test_the_scoring_sheet_lists_what_a_person_must_judge_with_blank_columns_and_the_automatic_proxy():
    records = [rec("full", "medium", "A01", question="질문?", answer_text="답입니다.", expected=["구매 규정 > 제2장"], cited_passages=["승인한다."]), rec("full", "medium", "N01", category="no_evidence", question="없나?", answer_text="")]

    text = generation.scoring_sheet(records)

    rows = list(csv.DictReader(io.StringIO(text)))
    assert [row["case_id"] for row in rows] == ["A01"]  # 사람이 채점하는 것은 정답이 있는 질의뿐이다
    assert rows[0]["human_correct"] == "" and rows[0]["human_claims_supported"] == "" and rows[0]["auto_expected_cited"] == "True"
    assert {"answer_text", "expected_evidence", "cited_passages", "human_notes"} <= set(rows[0])


@pytest.mark.django_db
def test_the_command_prints_the_plan_and_makes_no_call_without_the_confirm_flag(settings, tmp_path, monkeypatch, shared_build):
    settings.ANTHROPIC_API_KEY = SECRET
    built = []
    monkeypatch.setattr(generation, "make_anthropic_provider", lambda arm: built.append(arm))
    out = io.StringIO()

    with pytest.raises(CommandError) as caught:
        call_command("eval_generation", "--embedder", "fake", "--results-dir", str(tmp_path), "--limit", "2", "--stages", "effort", stdout=out)

    text = out.getvalue()
    assert built == [] and "--confirm-anthropic-calls" in str(caught.value)
    assert "계획 호출" in text and "최악" in text and "$" in text
    assert SECRET not in text + str(caught.value)
    assert not (tmp_path / "generation_calls.jsonl").exists()


@pytest.mark.django_db
def test_the_command_with_the_flag_runs_the_plan_writes_the_files_and_never_prints_the_key(settings, tmp_path, monkeypatch, shared_build):
    settings.ANTHROPIC_API_KEY = SECRET
    monkeypatch.setattr(generation, "make_anthropic_provider", lambda arm: FakeProvider())
    out = io.StringIO()

    call_command(
        "eval_generation", "--embedder", "fake", "--results-dir", str(tmp_path), "--limit", "2", "--stages", "effort,sweep", "--arms", "low,medium", "--turns", "1,2",
        "--max-spend-usd", "5", "--confirm-anthropic-calls", stdout=out,
    )

    lines = [json.loads(line) for line in (tmp_path / "generation_calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2 * 2 + 2 * 2 and {line["stage"] for line in lines} == {"effort", "sweep"}
    summary = json.loads((tmp_path / "generation_summary.json").read_text(encoding="utf-8"))
    assert summary["summary"]["calls"] == 8 and "proposals" in summary and summary["stopped_by_cap"] is False
    assert (tmp_path / "scoring_sheet.csv").exists()
    assert SECRET not in out.getvalue() and SECRET not in (tmp_path / "generation_calls.jsonl").read_text(encoding="utf-8")


@pytest.mark.django_db
def test_a_small_cap_stops_the_run_early_and_says_so_while_keeping_what_was_paid_for(settings, tmp_path, monkeypatch, shared_build):
    settings.ANTHROPIC_API_KEY = SECRET
    monkeypatch.setattr(generation, "make_anthropic_provider", lambda arm: FakeProvider())
    out = io.StringIO()

    call_command("eval_generation", "--embedder", "fake", "--results-dir", str(tmp_path), "--limit", "3", "--stages", "effort", "--arms", "low", "--max-spend-usd", "0.0001", "--confirm-anthropic-calls", stdout=out)

    assert "한도" in out.getvalue()
    summary = json.loads((tmp_path / "generation_summary.json").read_text(encoding="utf-8"))
    assert summary["stopped_by_cap"] is True and summary["summary"]["calls"] == 0


@pytest.mark.django_db
def test_a_second_run_resumes_without_repeating_finished_calls(settings, tmp_path, monkeypatch, shared_build):
    settings.ANTHROPIC_API_KEY = SECRET
    created = []
    monkeypatch.setattr(generation, "make_anthropic_provider", lambda arm: created.append(arm) or FakeProvider())
    args = ["eval_generation", "--embedder", "fake", "--results-dir", str(tmp_path), "--limit", "2", "--stages", "effort", "--arms", "low", "--max-spend-usd", "5", "--confirm-anthropic-calls"]

    call_command(*args, stdout=io.StringIO())
    first = (tmp_path / "generation_calls.jsonl").read_text(encoding="utf-8")
    call_command(*args, "--resume", stdout=io.StringIO())

    assert (tmp_path / "generation_calls.jsonl").read_text(encoding="utf-8") == first


def test_without_an_anthropic_key_the_command_refuses_before_any_call(settings, tmp_path):
    settings.ANTHROPIC_API_KEY = ""

    with pytest.raises(CommandError, match="ANTHROPIC_API_KEY"):
        call_command("eval_generation", "--embedder", "fake", "--results-dir", str(tmp_path), "--confirm-anthropic-calls", stdout=io.StringIO())


def test_the_real_provider_factory_builds_the_sdk_provider_with_the_arm_settings(settings):
    settings.ANTHROPIC_API_KEY = SECRET

    provider = generation.make_anthropic_provider(generation.ARMS["adaptive-medium"])

    assert isinstance(provider, AnthropicProvider)
    assert (provider.thinking, provider.effort, provider.model) == ("adaptive", "medium", settings.GENERATION_MODEL)


def test_a_real_sdk_call_through_a_stub_transport_is_recorded_with_usage_and_model(settings):
    settings.ANTHROPIC_API_KEY = SECRET
    body = {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5", "stop_reason": "end_turn", "stop_sequence": None,
        "content": [{"type": "text", "text": "답", "citations": [{"type": "search_result_location", "cited_text": "가", "source": "kh:chunk:x", "title": "t", "search_result_index": 0, "start_block_index": 0, "end_block_index": 1}]}],
        "usage": {"input_tokens": 321, "output_tokens": 45, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
    }
    provider = AnthropicProvider(api_key=SECRET, model="claude-sonnet-5-5", timeout=5, max_retries=0, max_tokens=1500, effort="low", transport=httpx2.MockTransport(lambda r: httpx2.Response(200, json=body)))
    guard = generation.SpendGuard(cap_micro=10**9)
    recording = generation.RecordingProvider(provider, guard)

    recording.generate(request_of())

    assert recording.calls[0].response.usage.input_tokens == 321 and recording.calls[0].response.response_model == "claude-sonnet-5-5"
    assert guard.spent_micro == 321 * 2 + 45 * 10  # 입력 $2, 출력 $10 per MTok


@pytest.mark.django_db
def test_the_fake_provider_option_runs_the_whole_flow_without_a_key_and_labels_the_result(settings, tmp_path, shared_build):
    settings.ANTHROPIC_API_KEY = ""
    out = io.StringIO()

    call_command("eval_generation", "--embedder", "fake", "--provider", "fake", "--results-dir", str(tmp_path), "--limit", "2", "--stages", "effort", "--arms", "low", "--max-spend-usd", "5", stdout=out)

    summary = json.loads((tmp_path / "generation_summary.json").read_text(encoding="utf-8"))
    assert summary["summary"]["calls"] == 2 and "local proof" in summary["provenance"]["embedding"]
    assert "공개 수치가 아니다" in out.getvalue()


@pytest.mark.django_db
def test_a_call_that_reindexes_a_document_leaves_the_world_usable_for_the_next_call(world, data):
    guard = generation.SpendGuard(cap_micro=10**9)
    factory = lambda arm: FakeProvider()  # noqa: E731

    generation.execute(world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "F16", None), provider_factory=factory, guard=guard)  # travel-policy를 재색인하고 되돌린다
    record = generation.execute(world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "F01", None), provider_factory=factory, guard=guard)  # 같은 문서의 이전 청크를 다시 찾는다

    assert record["status"] in ("answered", "evidence_only", "withheld") and record["prior_questions"]


# PR #40 리뷰 반영: 지출 상한은 결과 디렉터리의 누적 값이고, --limit 0은 전체가 아니다.

@pytest.mark.django_db
def test_the_spend_cap_counts_what_the_earlier_runs_of_the_same_directory_already_spent(settings, tmp_path, monkeypatch, shared_build):
    base = ["eval_generation", "--embedder", "fake", "--provider", "fake", "--results-dir", str(tmp_path), "--stages", "effort", "--arms", "low"]
    call_command(*base, "--limit", "2", "--max-spend-usd", "5", stdout=io.StringIO())
    spent = json.loads((tmp_path / "generation_summary.json").read_text(encoding="utf-8"))["summary"]["spent_micro"]
    assert spent > 0
    monkeypatch.setattr(generation, "worst_case_micro", lambda request: 20_000)
    cap_usd = (spent + 20_000 - 1) / 1_000_000  # 이번 실행만 보면 20,000이 들어가지만 누적(spent + 20,000)으로는 한도를 1 마이크로 달러 넘는다
    out = io.StringIO()

    call_command(*base, "--limit", "3", "--max-spend-usd", f"{cap_usd:.6f}", "--resume", stdout=out)

    lines = (tmp_path / "generation_calls.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2  # 세 번째 호출은 보내지 않았다
    summary = json.loads((tmp_path / "generation_summary.json").read_text(encoding="utf-8"))
    assert summary["stopped_by_cap"] is True
    text = out.getvalue()
    assert "이미 쓴 금액" in text and "남은 한도" in text and "누적" in text


@pytest.mark.django_db
def test_a_resume_with_room_left_runs_the_remaining_calls_and_the_total_stays_under_the_cap(settings, tmp_path, shared_build):
    base = ["eval_generation", "--embedder", "fake", "--provider", "fake", "--results-dir", str(tmp_path), "--stages", "effort", "--arms", "low"]
    call_command(*base, "--limit", "2", "--max-spend-usd", "5", stdout=io.StringIO())

    call_command(*base, "--limit", "3", "--max-spend-usd", "5", "--resume", stdout=io.StringIO())

    summary = json.loads((tmp_path / "generation_summary.json").read_text(encoding="utf-8"))
    assert summary["summary"]["calls"] == 3 and summary["stopped_by_cap"] is False
    assert summary["summary"]["spent_micro"] <= 5_000_000


def test_a_limit_of_zero_is_an_empty_plan_not_the_whole_plan(data):
    plan = generation.build_plan(data, stages=("effort", "full", "sweep"), arms=("low",), turns=(1, 2), full_arm="medium", limit=0)

    assert plan == []


@pytest.mark.django_db
def test_the_limit_option_refuses_zero_and_negative_values(tmp_path, shared_build):
    for bad in ("0", "-1"):
        with pytest.raises(CommandError, match="limit"):
            call_command("eval_generation", "--embedder", "fake", "--provider", "fake", "--results-dir", str(tmp_path), "--limit", bad, stdout=io.StringIO())


# 이슈 42: 판정과 인용 대조가 바뀐 뒤에도 채점이 맞는다

class WithGlue(FakeProvider):
    def generate(self, request):
        response = super().generate(request)
        return replace(response, parts=[TextPart("참고로"), *response.parts])


class Refusing(FakeProvider):
    def generate(self, request):
        response = super().generate(request)
        return replace(response, parts=[TextPart("제공된 문서에서는 이 내용에 답할 수 없습니다.")])


class CalibratedLikeVoyage(FakeEmbedder):
    """진짜 모델처럼 보정된 τ를 갖는 모델 이름을 쓰는 임베더(벡터는 가짜라 유사도가 낮다)."""

    model_key = "voyage-4"


@pytest.mark.django_db
def test_allowed_glue_is_not_an_uncited_claim_and_is_counted_on_its_own(world, data):
    record = generation.execute(
        world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "A01", None), provider_factory=lambda arm: WithGlue(), guard=generation.SpendGuard(cap_micro=10**9)
    )

    assert record["uncited_parts"] == 0 and record["glue_parts"] == 1 and record["total_parts"] == 1
    assert record["valid_citation"] is True and record["status"] == "answered"


@pytest.mark.django_db
def test_a_refusal_with_no_citation_is_withheld_and_counts_as_a_correct_withhold(world, data):
    record = generation.execute(
        world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "N01", None), provider_factory=lambda arm: Refusing(), guard=generation.SpendGuard(cap_micro=10**9)
    )

    assert record["status"] == "withheld" and record["withheld_ok"] is True
    assert record["uncited_parts"] == 1 and record["valid_citation"] is False


@pytest.mark.django_db
def test_a_model_with_a_calibrated_tau_withholds_below_it_before_any_generation_call(world, data):
    provider = Scripted()
    call = generation.PlannedCall("full", "medium", "N01", None)

    record = generation.execute(world, data, CalibratedLikeVoyage(), call, provider_factory=lambda arm: provider, guard=generation.SpendGuard(cap_micro=10**9))

    assert record["status"] == "withheld" and record["withheld_ok"] is True
    assert provider.requests == []  # τ 미만이면 모델을 부르지 않는다


def test_the_summary_reports_glue_blocks_next_to_the_uncited_rate():
    records = [rec("full", "medium", "A01", uncited_parts=1, total_parts=3, glue_parts=2, status="evidence_only", valid_citation=False), rec("full", "medium", "A02", uncited_parts=0, total_parts=2)]

    summary = generation.summarize(records)

    assert summary["uncited"]["glue_blocks"] == 2 and summary["uncited"]["blocks"] == 1


# 이슈 49: 인용 문단이 뒷받침하는 같은 문장 조각은 주장도 연결 글도 아니라 따로 센다

class WithSupportedClause(FakeProvider):
    """인용 문단의 앞 토큰 4개를 글자 그대로 인용 없는 조건절로 앞에 붙인다(문단에서 옮긴 글이라 뒷받침된다)."""

    def generate(self, request):
        response = super().generate(request)
        quoted = response.parts[0].citations[0].cited_text
        return replace(response, parts=[TextPart(" ".join(quoted.split()[:4]) + " "), *response.parts])


@pytest.mark.django_db
def test_a_supported_clause_is_counted_on_its_own_and_is_neither_an_uncited_claim_nor_glue(world, data):
    record = generation.execute(
        world, data, FakeEmbedder(), generation.PlannedCall("full", "medium", "A01", None), provider_factory=lambda arm: WithSupportedClause(), guard=generation.SpendGuard(cap_micro=10**9)
    )

    assert record["uncited_parts"] == 0 and record["supported_parts"] == 1 and record["glue_parts"] == 0 and record["total_parts"] == 1
    assert record["valid_citation"] is True and record["status"] == "answered"


def test_the_summary_reports_supported_blocks_next_to_glue_and_the_failing_uncited_blocks():
    records = [rec("full", "medium", "A01", uncited_parts=1, total_parts=3, glue_parts=2, supported_parts=3, status="evidence_only", valid_citation=False), rec("full", "medium", "A02", uncited_parts=0, total_parts=2)]

    summary = generation.summarize(records)

    assert summary["uncited"]["supported_blocks"] == 3 and summary["uncited"]["glue_blocks"] == 2 and summary["uncited"]["blocks"] == 1
