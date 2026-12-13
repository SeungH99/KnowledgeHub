"""검색 평가 관문(이슈 18, KH03, T14, 확장 D49). 하나라도 어기면 실패한다.

1. 전체 Recall@5 >= 80%
2. 형식마다 Recall@5 >= 80%, 형식마다 답변 가능 질의 5건 이상
3. 직전 기록(커밋된 `baseline/retrieval_record.json`)에서 적중이던 질의가 지금 빗나가지 않는다(질의별 비교). 직전 기록이 없으면 이 비교는 건너뛰고 그 사실을 적는다
4. 누출 0건: 30건의 후보, 탐침의 후보, 조립한 모델 입력(탐침·후속 질문 포함)

점수는 `retrieval.evaluate`의 보고서에서만 읽는다. 직전 기록은 `make_record`가 만든다(Phase B에서 사용자 녹화 뒤 한 번 커밋한다).
"""

from dataclasses import dataclass, field

THRESHOLD = 0.8
MIN_QUERIES_PER_FORMAT = 5
RECORD_VERSION = 1


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    skipped: bool = False


@dataclass(frozen=True)
class GateResult:
    checks: list = field(default_factory=list)

    @property
    def passed(self):
        return all(check.ok for check in self.checks)

    @property
    def failures(self):
        return [check for check in self.checks if not check.ok]


def _percent(value):
    return f"{value * 100:.1f}%"


def make_record(report, *, recorded_at=None, embedding_model=None, commit=None):
    """질의별 적중을 직전 기록으로 남긴다. 답변 가능 질의만 대상이다."""
    return {
        "record_version": RECORD_VERSION,
        "recorded_at": recorded_at,
        "embedding_model": embedding_model,
        "commit": commit,
        "summary": {"recall_at_5": report["summary"]["recall_at_5"], "per_format": {f: {"hits": s["hits"], "total": s["total"]} for f, s in report["summary"]["per_format"].items()}},
        "queries": {row["id"]: {"hit": bool(row["hit"]), "rank": row["rank"]} for row in report["cases"] if row["category"] == "answerable"},
    }


def check(report, *, previous=None, model_input_leaks=(), threshold=THRESHOLD):
    summary = report["summary"]
    checks = []
    overall = summary["recall_at_5"]
    checks.append(
        Check("overall_recall", overall >= threshold, f"전체 Recall@5 {_percent(overall)} ({summary['answerable_hits']}/{summary['answerable_total']}), 기준 {_percent(threshold)} 이상")
    )
    for fmt in sorted(summary["per_format"]):
        slot = summary["per_format"][fmt]
        recall = slot["hits"] / slot["total"]
        checks.append(Check(f"format_recall:{fmt}", recall >= threshold, f"{fmt} Recall@5 {_percent(recall)} ({slot['hits']}/{slot['total']}), 기준 {_percent(threshold)} 이상"))
        checks.append(
            Check(f"format_query_count:{fmt}", slot["total"] >= MIN_QUERIES_PER_FORMAT, f"{fmt} 답변 가능 질의 {slot['total']}건, 형식당 {MIN_QUERIES_PER_FORMAT}건 이상")
        )
    checks.append(_previous_check(report, previous))
    checks.append(Check("leaks", summary["leaks"] == 0, f"30건 후보의 누출 {summary['leaks']}건"))
    checks.append(Check("probe_leaks", summary["probe_leaks"] == 0, f"탐침 후보의 누출 {summary['probe_leaks']}건"))
    leaks = list(model_input_leaks)
    checks.append(Check("model_input_leaks", not leaks, f"조립한 모델 입력의 누출 {len(leaks)}건" + (f": {', '.join(leaks[:5])}" if leaks else "")))
    return GateResult(checks)


def _previous_check(report, previous):
    if previous is None:
        return Check("previous_record", True, "no previous record: 직전 기록이 없어 질의별 비교를 건너뜀(첫 기록은 --write-record로 남긴다)", skipped=True)
    now = {row["id"]: bool(row["hit"]) for row in report["cases"] if row["category"] == "answerable"}
    regressed = sorted(query for query, old in previous["queries"].items() if old["hit"] and query in now and not now[query])
    return Check("previous_record", not regressed, f"직전 기록보다 낮아진 질의 {len(regressed)}건" + (f": {', '.join(regressed)}" if regressed else ""))
