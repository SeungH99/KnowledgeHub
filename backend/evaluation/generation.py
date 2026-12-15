"""생성 평가 도구(이슈 18, KH-F08, OPEN-09·11·14). 사용자가 진짜 Claude 키로 수동 실행한다(이 저장소의 자동 시험은 가짜 공급자와 가짜 전송뿐이다).

세 단계(`PlannedCall.stage`):
- effort: 답변 가능 20건을 효과 설정 쌍(thinking, effort) 세 가지로 비교한다(OPEN-14). 공식 문서(2026-12-13 마이그레이션 가이드): Sonnet 5.5의 thinking은 adaptive와 between_tools뿐이고
  between_tools는 effort high 이하에서만 받는다. 기본 세 가지는 between_tools+low, between_tools+medium(현재 설정), adaptive+medium이다.
- full: 평가셋 30건과 후속 질문 20건을 설정된 effort·T·P로 한 번씩(첫 전체 실행이 공개 수치다).
- sweep: 후속 질문 20건을 T=1..5로 돌려 입력 토큰 p50·p95와 후속 정확 응답률(기계 대용 지표)을 잰다(OPEN-11).
모델은 운영과 같은 `claude-sonnet-5-5`이고 서버 측 fallback은 보내지 않으며(공급자 코드) `response.model`이 설정 모델과 다르면 `fallback`으로 표시한다.
채점은 서버가 인용 없는 문장을 거르기 전의 원 답변(`RecordingProvider`가 잡은 `ProviderResponse`)으로 한다. 기계가 채점하는 것: 유효 인용, 정답 근거 인용 여부(버전·위치·문단), 보류 10/10, 누출, 인용 없는 블록 비율.
사람이 채점하는 것: 정확 응답(정답인가), 핵심 주장 근거(점수표 `scoring_sheet.csv`). 지출은 이 도구의 `SpendGuard`가 호출 전 최악 비용으로 막고 앱의 일일 상한 로직은 건드리지 않는다
(평가 프로세스 안에서만 앱 상한 설정을 크게 덮어쓴다. DB 행은 호출마다 되돌린다).
"""

import csv
import io
import math
import time
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction
from django.test.utils import override_settings

from answers.providers.anthropic_provider import AnthropicProvider
from answers.providers.base import Outcome, Usage
from answers.spend import cost_micro_usd, estimate_worst_case
from answers.verify import CLAIM, GLUE, SUPPORTED, SentChunk, judge_uncited, resolver_of, verify
from evaluation import leakcheck, pipeline_run, retrieval

MICRO = 1_000_000


@dataclass(frozen=True)
class Arm:
    thinking: str
    effort: str


ARMS = {
    "low": Arm("between_tools", "low"),
    "medium": Arm("between_tools", "medium"),
    "adaptive-medium": Arm("adaptive", "medium"),
}
DEFAULT_ARMS = ("low", "medium", "adaptive-medium")
DEFAULT_TURNS = (1, 2, 3, 4, 5)
# 호출 전에 계획으로만 쓰는 어림값(실제 비용이 아니다): 글자당 입력 1토큰, 출력 400토큰.
EXPECTED_OUTPUT_TOKENS = 400


class SpendCapReached(BaseException):
    """이 평가의 지출 한도에 닿았다. 처리 스레드의 `except Exception`이 삼키지 않게 BaseException이다."""


def worst_case_micro(request):
    return estimate_worst_case(request, settings.GENERATION_MAX_TOKENS)


@dataclass
class SpendGuard:
    cap_micro: int
    spent_micro: int = 0
    calls: int = 0

    def check(self, worst_micro):
        if self.spent_micro + worst_micro > self.cap_micro:
            raise SpendCapReached(f"지출 {self.spent_micro} + 최악 {worst_micro} > 한도 {self.cap_micro} (마이크로 달러)")

    def charge(self, response, worst_micro):
        self.calls += 1
        if response.usage is not None:
            cost = cost_micro_usd(response.usage)
        else:
            cost = worst_micro if response.possibly_billed else 0
        self.spent_micro += cost
        return cost


@dataclass
class Call:
    request: object
    response: object
    worst_micro: int
    cost_micro: int


class RecordingProvider:
    """공급자를 감싸 호출 전 지출 한도를 확인하고 원 응답(거르기 전)을 잡는다."""

    def __init__(self, inner, guard):
        self.inner = inner
        self.guard = guard
        self.calls = []
        self.requests = []

    def generate(self, request):
        worst = worst_case_micro(request)
        self.guard.check(worst)
        self.requests.append(request)
        response = self.inner.generate(request)
        self.calls.append(Call(request, response, worst, self.guard.charge(response, worst)))
        return response


def make_anthropic_provider(arm):
    """진짜 공급자(공식 SDK). 키는 설정에서만 읽고 어디에도 쓰지 않는다."""
    return AnthropicProvider(
        api_key=settings.ANTHROPIC_API_KEY,
        model=settings.GENERATION_MODEL,
        timeout=settings.GENERATION_REQUEST_TIMEOUT_SECONDS,
        max_retries=settings.GENERATION_MAX_RETRIES,
        max_tokens=settings.GENERATION_MAX_TOKENS,
        effort=arm.effort,
        thinking=arm.thinking,
        retry_after_cap_seconds=settings.GENERATION_RETRY_AFTER_CAP_SECONDS,
    )


# 계획

@dataclass(frozen=True)
class PlannedCall:
    stage: str  # effort | full | sweep
    arm: str
    case_id: str
    turns: int | None  # sweep의 T. 그 밖은 None(설정의 T)

    @property
    def key(self):
        return f"{self.stage}|{self.arm}|{self.case_id}|{self.turns}"


def build_plan(data, *, stages, arms, turns, full_arm, limit=None):
    cases = data.answerable[:limit] if limit is not None else data.answerable  # limit 0은 빈 계획이다(전체가 아니다)
    firsts = data.cases[:limit] if limit is not None else data.cases
    follows = data.followups[:limit] if limit is not None else data.followups
    plan = []
    if "effort" in stages:
        plan += [PlannedCall("effort", arm, case.id, None) for arm in arms for case in cases]
    if "full" in stages:
        plan += [PlannedCall("full", full_arm, case.id, None) for case in firsts]
        plan += [PlannedCall("full", full_arm, follow.id, None) for follow in follows]
    if "sweep" in stages:
        plan += [PlannedCall("sweep", full_arm, follow.id, t) for follow in follows for t in turns]
    return plan


def remaining(plan, done_keys):
    return [call for call in plan if call.key not in done_keys]


# 실행과 기계 채점

class _Rollback(Exception):
    pass


def _spec(data, case_id):
    """(분류, 질문, 정답 근거, 후속 질문 또는 None, 기대 상태)."""
    for case in data.cases:
        if case.id == case_id:
            expect = "answered" if case.category == "answerable" else "withheld"
            return case.category, case.question, case.accepted, None, expect
    for probe in data.probes:
        if probe.id == case_id:
            return "probe", probe.question, [], None, None
    for follow in data.followups:
        if follow.id == case_id:
            return "followup", follow.question, follow.accepted, follow, follow.expect_status
    raise KeyError(case_id)


def _banned(world, data):
    cached = getattr(world, "_banned_strings", None)
    if cached is None:
        cached = world._banned_strings = leakcheck.forbidden(world, data)
    return cached


def _input_chars(request):
    chars = len(request.system) + len(request.question) + sum(len(q) for q in request.prior_questions)
    return chars + sum(len(r.title) + sum(len(p) for p in r.paragraphs) for r in request.results)


def _sent_of(request):
    from uuid import UUID

    return [SentChunk(UUID(r.source.removeprefix("kh:chunk:")), r.paragraphs) for r in request.results]


def execute(world, data, embedder, call, *, provider_factory, guard):
    """계획의 호출 하나를 실제 질의 파이프라인으로 돌리고 기계 채점한 기록(JSON으로 저장할 딕셔너리)을 돌려준다. DB 행은 되돌린다."""
    arm = ARMS[call.arm]
    category, question, accepted, follow, expect = _spec(data, call.case_id)
    recording = RecordingProvider(provider_factory(arm), guard)
    turns_used = (call.turns or settings.QUERY_PRIOR_TURNS) if follow else None
    overrides = {
        "GENERATION_ENABLED": True,
        "GENERATION_DAILY_CAP_MICRO_USD": 10**13,  # 이 평가의 한도는 SpendGuard가 맡는다. 앱의 상한 로직은 그대로고 이 프로세스의 설정 값만 크게 둔다
        "GENERATION_EFFORT": arm.effort,
    }
    if follow:
        overrides["QUERY_PRIOR_TURNS"] = turns_used
    started = time.monotonic()
    record = None
    try:
        with transaction.atomic(), override_settings(**overrides):
            conversation, prior_sent = None, 0
            if follow:
                if follow.reindex:
                    pipeline_run.reindex(world, follow.reindex, embedder)
                conversation = pipeline_run.seed_history(world, data.eval_username, follow.history)
            run = pipeline_run.run_question(world, data.eval_username, question, recording, conversation=conversation, embedder=embedder)
            if follow and run.request is not None:
                prior_ids = {str(c) for turn in conversation.turns.order_by("-position")[:turns_used] for c in turn.cited_chunk_ids}
                prior_sent = sum(1 for r in run.request.results if r.source.removeprefix("kh:chunk:") in prior_ids)
            record = _record(world, data, call, category, question, accepted, expect, recording, run, turns_used, prior_sent, time.monotonic() - started)
            raise _Rollback
    except _Rollback:
        pass
    finally:
        if follow:
            for key in follow.reindex:  # 재색인은 되돌렸지만 파이썬 쪽 문서 객체의 활성 포인터는 되돌아오지 않으므로 다시 읽는다
                world.documents[key].refresh_from_db()
    return record


def _record(world, data, call, category, question, accepted, expect, recording, run, turns_used, prior_sent, elapsed):
    first = recording.calls[0] if recording.calls else None
    raw = first.response if first else None
    request = run.request
    valid = uncited = total = glue_parts = supported_parts = None
    parts = []
    if raw is not None and raw.outcome is Outcome.OK:
        sent = _sent_of(request)
        valid = verify(raw.parts, sent).ok
        # 연결 글(짧고 숫자·부정 표지 없는 인용 없는 조각)과 인용 문단이 뒷받침하는 같은 문장 조각(이슈 49)은 주장이 아니라 따로 센다(이슈 42).
        # `uncited_parts`는 서버가 떨어뜨리는 주장만 센다. 인용 없는 비율은 주장만 본다.
        kinds = [judgement.kind if judgement else None for judgement in judge_uncited(raw.parts, resolver_of(sent))]
        total = sum(1 for kind in kinds if kind in (None, CLAIM))
        uncited, glue_parts, supported_parts = (sum(1 for kind in kinds if kind == wanted) for wanted in (CLAIM, GLUE, SUPPORTED))
        parts = [{"text": p.text, "citations": [{"source": c.source, "cited_text": c.cited_text, "search_result_index": c.search_result_index, "start_block_index": c.start_block_index, "end_block_index": c.end_block_index} for c in p.citations]} for p in raw.parts]
    usage = raw.usage if raw is not None and raw.usage is not None else Usage()
    cited_ids = [item["chunk_id"] for item in run.result.get("citations", [])] if run.events[-1][0] == "result" else []
    expected_cited = None
    if accepted:
        from uuid import UUID

        described = retrieval.describe(world, [UUID(c) for c in cited_ids]) if cited_ids else []
        expected_cited = run.status == "answered" and retrieval.rank_of(accepted, described) is not None
    withheld_ok = (run.status == "withheld") if expect == "withheld" else None
    banned = _banned(world, data)
    raw_text = "\n".join(p["text"] for p in parts)
    for typed in sorted({run.question, *(request.prior_questions if request else [])}, key=len, reverse=True):
        raw_text = raw_text.replace(typed, "")
    leaks = sorted(set(pipeline_run.leaks(run, banned)) | {s for s in banned if s in raw_text})
    return {
        "stage": call.stage,
        "arm": call.arm,
        "case_id": call.case_id,
        "category": category,
        "turns": turns_used,
        "question": question,
        "status": run.status,
        "reason": run.reason,
        "outcome": raw.outcome.value if raw is not None else None,
        "response_model": raw.response_model if raw is not None else None,
        "fallback": bool(raw is not None and raw.response_model and raw.response_model != settings.GENERATION_MODEL),
        "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens, "cache_read_input_tokens": usage.cache_read_input_tokens, "cache_creation_input_tokens": usage.cache_creation_input_tokens},
        "cost_micro": first.cost_micro if first else 0,
        "worst_case_micro": first.worst_micro if first else 0,
        "input_chars": _input_chars(request) if request else 0,
        "prior_questions": list(request.prior_questions) if request else [],
        "question_blocks": pipeline_run.text_blocks(request) if request else [],
        "prior_chunks_sent": prior_sent,
        "raw_parts": parts,
        "total_parts": total or 0,
        "uncited_parts": uncited or 0,
        "glue_parts": glue_parts or 0,
        "supported_parts": supported_parts or 0,
        "valid_citation": valid,
        "expected_cited": expected_cited,
        "withheld_ok": withheld_ok,
        "leaks": leaks,
        "answer_text": "".join(p["text"] for p in parts),
        "expected": [f"{e.doc} · {e.locator}" for e in accepted],
        "cited_passages": [c["cited_text"] for p in parts for c in p["citations"]],
        "elapsed_s": round(elapsed, 2),
    }


# 요약과 제안

def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def _dist(values):
    return {"p50": percentile(values, 0.5), "p95": percentile(values, 0.95), "max": max(values) if values else None}


def _rate(values):
    values = [v for v in values if v is not None]
    return sum(1 for v in values if v) / len(values) if values else None


def summarize(records):
    effort = {}
    for arm in sorted({r["arm"] for r in records if r["stage"] == "effort"}):
        rows = [r for r in records if r["stage"] == "effort" and r["arm"] == arm]
        effort[arm] = {
            "calls": len(rows),
            "expected_cited": _rate([r["expected_cited"] for r in rows]),
            "valid_citation": _rate([r["valid_citation"] for r in rows]),
            "cost_micro": _dist([r["cost_micro"] for r in rows]),
            "output_tokens": _dist([r["usage"]["output_tokens"] for r in rows]),
        }
    sweep = {}
    for turns in sorted({r["turns"] for r in records if r["stage"] == "sweep"}):
        rows = [r for r in records if r["stage"] == "sweep" and r["turns"] == turns]
        sweep[str(turns)] = {
            "calls": len(rows),
            "accuracy": _rate([r["expected_cited"] if r.get("expected_cited") is not None else r.get("withheld_ok") for r in rows]),
            "input_tokens": _dist([r["usage"]["input_tokens"] for r in rows]),
            "prior_chunks": {"p95": percentile([r["prior_chunks_sent"] for r in rows], 0.95)},
            "cost_micro": _dist([r["cost_micro"] for r in rows]),
        }
    held = [r for r in records if r["category"] in ("no_evidence", "out_of_permission") and r["withheld_ok"] is not None]
    blocks, total_blocks = sum(r["uncited_parts"] for r in records), sum(r["total_parts"] for r in records)
    paid = [r["cost_micro"] for r in records]
    return {
        "calls": len(records),
        "effort": effort,
        "sweep": sweep,
        "withheld": {"ok": sum(1 for r in held if r["withheld_ok"]), "total": len(held)},
        "uncited": {"blocks": blocks, "total_blocks": total_blocks, "rate": blocks / total_blocks if total_blocks else None, "downgraded_calls": sum(1 for r in records if r["uncited_parts"] and r["status"] != "answered"), "glue_blocks": sum(r.get("glue_parts", 0) for r in records), "supported_blocks": sum(r.get("supported_parts", 0) for r in records)},
        "leaks": sum(len(r["leaks"]) for r in records),
        "fallbacks": sum(1 for r in records if r["fallback"]),
        "models": sorted({r["response_model"] for r in records if r["response_model"]}),
        "overall_cost_micro": _dist(paid),
        "spent_micro": sum(paid),
    }


def propose(summary, *, budget_usd, reserved_usd, public_days, sessions_per_day):
    """제안만 한다(확정이 아니다). 일일 상한 = (예산 - 다른 몫 - 이 평가 지출) / 공개 기간, 세션 한도 = 일일 상한 / (하루 세션 수 x 호출 p95 비용),
    T = 후속 정확 응답률이 더 오르지 않는 최소 T, P = 그 T에서 다시 보낸 이전 청크 수의 p95, effort = 기계 대용 지표가 같으면 가장 싼 설정."""
    spent_usd = summary["spent_micro"] / MICRO
    daily_cap = max(0.0, (budget_usd - reserved_usd - spent_usd) / public_days)
    p95_usd = (summary["overall_cost_micro"]["p95"] or 0) / MICRO
    session_limit = int(daily_cap // (sessions_per_day * p95_usd)) if p95_usd else None
    sweep = summary["sweep"]
    best = max((v["accuracy"] for v in sweep.values() if v["accuracy"] is not None), default=None)
    turns = next((int(t) for t in sorted(sweep, key=int) if sweep[t]["accuracy"] == best), None) if best is not None else None
    prior = sweep[str(turns)]["prior_chunks"]["p95"] if turns is not None else None
    arms = summary["effort"]
    top = max(((v["expected_cited"] or 0, v["valid_citation"] or 0) for v in arms.values()), default=None)
    tied = [name for name, v in arms.items() if (v["expected_cited"] or 0, v["valid_citation"] or 0) == top]
    chosen = min(tied, key=lambda name: arms[name]["cost_micro"]["p50"] or 0) if tied else None
    return {
        "confirmed": False,
        "note": "제안일 뿐이다. 값은 사용자 확인 뒤 config/limits.py에 넣는다(OPEN-11·14). 가정: 공개 기간·하루 세션 수·다른 몫은 인자 값이다.",
        "params": {"budget_usd": budget_usd, "reserved_usd": reserved_usd, "public_days": public_days, "sessions_per_day": sessions_per_day},
        "daily_cap_usd": daily_cap,
        "session_generation_limit": session_limit,
        "T": turns,
        "P": math.ceil(prior) if prior is not None else None,
        "effort": {"arm": chosen, "arms": ARMS[chosen].__dict__ if chosen else None, "needs_human_scoring": True},
        "max_single_call_usd": (summary["overall_cost_micro"]["max"] or 0) / MICRO,
    }


def scoring_sheet(records):
    """사람이 채점할 점수표(CSV). 정답 근거가 있는 호출만 담고 사람 열은 비워 둔다. 사람이 채점하는 지표: 정확 응답(정답인가), 핵심 주장 근거."""
    out = io.StringIO()
    columns = ["stage", "arm", "case_id", "turns", "question", "answer_text", "expected_evidence", "cited_passages", "auto_expected_cited", "human_correct", "human_claims_supported", "human_claims_total", "human_notes"]
    writer = csv.DictWriter(out, columns, lineterminator="\n")
    writer.writeheader()
    for r in records:
        if not r.get("expected"):
            continue
        writer.writerow(
            {
                "stage": r["stage"], "arm": r["arm"], "case_id": r["case_id"], "turns": r["turns"] or "", "question": r["question"], "answer_text": r.get("answer_text", ""),
                "expected_evidence": " | ".join(r["expected"]), "cited_passages": " | ".join(r.get("cited_passages", [])), "auto_expected_cited": r["expected_cited"],
                "human_correct": "", "human_claims_supported": "", "human_claims_total": "", "human_notes": "",
            }
        )
    return out.getvalue()
