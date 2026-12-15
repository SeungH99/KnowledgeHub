"""저장된 실제 응답 재채점(이슈 49). 새 API 호출 없이 `generation_calls.jsonl`의 `raw_parts`로 인용 대조(`answers.verify`)를 다시 돌린다.

기록에는 보낸 문단이 없어(`sent[]`를 다시 만들 수 없다) 인용 본문 `cited_text`를 인용 문단 글로 삼는다. 운영 대조는 보낸 문단을 쓰고 `cited_text`가 그 문단과
같은지 확인하므로(공백 무시) 같은 글이다. 한 가지 차이: 인용 범위가 문단 여럿이면 운영은 문단마다 따로 후보지만 기록은 이어 붙은 글 하나라 쪼갤 수 없다(그런 인용 수는
요약 `multi_paragraph_citations`로 알린다). 청크 전체를 아는 것이 아니므로 "인용하지 않은 옆 문단"의 글은 지원 글에 들지 않는다(운영과 같다).
인용 번호 범위·청크 일치는 여기서 보지 않는다(기록이 이미 운영에서 통과한 응답이다).
"""

from dataclasses import dataclass
from uuid import UUID

from answers.providers.base import Citation, TextPart
from answers.verify import CHECK_FAILED, SUPPORTED, SupportReport, judge_uncited, verify_with


def _resolve(citation):
    """기록용 대조: 출처가 `kh:chunk:{uuid}` 꼴이면 (청크 ID, 인용 본문)이다."""
    prefix = "kh:chunk:"
    if not citation.source.startswith(prefix):
        return None
    try:
        return UUID(citation.source[len(prefix):]), [citation.cited_text]
    except ValueError:
        return None


def parts_of(record):
    return [
        TextPart(raw["text"], [Citation(c["source"], c["cited_text"], c["search_result_index"], c["start_block_index"], c["end_block_index"]) for c in raw["citations"]])
        for raw in record["raw_parts"]
    ]


@dataclass(frozen=True)
class AcceptedPart:
    text: str
    support: str
    report: SupportReport


@dataclass
class Rescored:
    record: dict
    before_ok: bool
    after_ok: bool
    before_failure: str | None  # CITATION_CHECK_FAILED, NO_VERIFIED_CITATION(인용이 하나도 없는 응답은 인용 대조 실패가 아니라 보류다) 또는 None
    accepted: list

    @property
    def flipped(self):
        return self.after_ok and self.before_failure == CHECK_FAILED

    @property
    def label(self):
        turns = self.record.get("turns")
        return self.record["case_id"] + (f" T{turns}" if turns else "")


def rescore_record(record):
    parts = parts_of(record)
    before = verify_with(parts, _resolve, accept_supported=False)
    after = verify_with(parts, _resolve)
    accepted = [
        AcceptedPart(part.text, judgement.support, judgement.report)
        for part, judgement in zip(parts, judge_uncited(parts, _resolve))
        if judgement is not None and judgement.kind == SUPPORTED
    ]
    return Rescored(record, before.ok, after.ok, before.failure, accepted)


def summarize(records, *, follow_up=None):
    """`follow_up`가 True면 후속 질문 기록만, False면 그 밖의 기록만, None이면 전부다."""
    chosen = [r for r in records if follow_up is None or (r.get("category") == "followup") == follow_up]
    results = [rescore_record(r) for r in chosen]
    rows = [
        {
            "case_id": result.label,
            "flips_call": result.flipped,
            "text": accepted.text,
            "support": accepted.support,
            "head": accepted.report.head,
            "paragraph_index": accepted.report.paragraph_index,
        }
        for result in results
        for accepted in result.accepted
    ]
    return {
        "calls": len(results),
        "recorded_failed": sum(1 for r in chosen if r.get("reason") == "CITATION_CHECK_FAILED"),
        "failed_before": sum(1 for result in results if result.before_failure == CHECK_FAILED),
        "flipped": sum(1 for result in results if result.flipped),
        "flipped_cases": [result.label for result in results if result.flipped],
        "accepted_parts": rows,
        "multi_paragraph_citations": sum(
            1 for result in results for raw in result.record["raw_parts"] for citation in raw["citations"] if citation["end_block_index"] - citation["start_block_index"] > 1
        ),
    }
