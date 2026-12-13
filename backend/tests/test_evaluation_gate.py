"""검색 평가 관문(이슈 18, KH03, T14, 확장 D49): 전체 Recall@5 80% 이상 AND 형식마다 80% 이상(형식당 5건 이상) AND 직전 기록보다 낮지 않음, 누출 0건. 하나라도 어기면 실패한다."""

from dataclasses import replace

import pytest

from evaluation import dataset, gate, retrieval
from library.embeddings.fake import FakeEmbedder
from tests.evaluation_helpers import module_world, world  # noqa: F401


def report(md=(7, 7), txt=(6, 6), pdf=(7, 7), leaks=0, probe_leaks=0, hit_overrides=None):
    """형식별 (적중, 전체)로 가짜 보고서를 만든다. 질의 ID는 형식 이름과 번호다."""
    cases = []
    for fmt, (hits, total) in {"md": md, "txt": txt, "pdf": pdf}.items():
        for index in range(total):
            cases.append({"id": f"{fmt}{index}", "category": "answerable", "format": fmt, "hit": index < hits, "rank": 1 if index < hits else None})
    for key, hit in (hit_overrides or {}).items():
        next(row for row in cases if row["id"] == key)["hit"] = hit
    per_format = {}
    for row in cases:
        slot = per_format.setdefault(row["format"], {"hits": 0, "total": 0})
        slot["total"] += 1
        slot["hits"] += int(row["hit"])
    hits = sum(int(row["hit"]) for row in cases)
    return {
        "cases": cases,
        "summary": {
            "answerable_total": len(cases),
            "answerable_hits": hits,
            "recall_at_5": hits / len(cases),
            "per_format": {fmt: {**slot, "recall": slot["hits"] / slot["total"]} for fmt, slot in per_format.items()},
            "leaks": leaks,
            "probe_leaks": probe_leaks,
        },
    }


def failed(result):
    return {check.name for check in result.checks if not check.ok}


def test_a_report_meeting_every_condition_passes():
    result = gate.check(report(md=(6, 7), txt=(5, 6), pdf=(7, 7)))

    assert result.passed and not failed(result)


def test_the_overall_recall_below_eighty_percent_fails():
    result = gate.check(report(md=(5, 7), txt=(4, 6), pdf=(6, 7)))

    assert not result.passed and "overall_recall" in failed(result)


def test_one_format_below_eighty_percent_fails_even_when_the_overall_recall_is_fine():
    result = gate.check(report(md=(5, 7), txt=(6, 6), pdf=(7, 7)))  # 전체 90%, md 71%

    assert not result.passed
    assert failed(result) == {"format_recall:md"}


def test_a_format_with_fewer_than_five_answerable_queries_fails_the_coverage_check():
    result = gate.check(report(txt=(4, 4)))

    assert "format_query_count:txt" in failed(result)


def test_eighty_percent_exactly_passes_and_just_below_fails():
    assert gate.check(report(md=(4, 5), txt=(5, 5), pdf=(5, 5))).passed  # md 80%
    assert "format_recall:md" in failed(gate.check(report(md=(5, 7))))


def test_a_query_that_hit_in_the_previous_record_but_misses_now_fails_even_above_the_thresholds():
    previous = gate.make_record(report())
    now = report(hit_overrides={"md0": False})  # 전체 95%, md 86%

    result = gate.check(now, previous=previous)

    assert not result.passed and failed(result) == {"previous_record"}
    assert "md0" in [check for check in result.checks if check.name == "previous_record"][0].detail


def test_a_new_query_missing_is_not_a_regression_and_a_query_that_started_hitting_is_fine():
    before = report(md=(6, 7))
    previous = gate.make_record(before)
    now = report(md=(7, 7))

    assert gate.check(now, previous=previous).passed


def test_without_a_previous_record_the_comparison_is_skipped_with_a_note():
    result = gate.check(report(), previous=None)

    check = next(c for c in result.checks if c.name == "previous_record")
    assert result.passed and check.ok and check.skipped and "no previous record" in check.detail


@pytest.mark.parametrize(("options", "name"), [({"leaks": 1}, "leaks"), ({"probe_leaks": 1}, "probe_leaks")])
def test_any_leak_fails(options, name):
    assert name in failed(gate.check(report(**options)))


def test_a_leak_in_the_assembled_model_input_fails():
    result = gate.check(report(), model_input_leaks=["A01: 카나리아-영업-7391"])

    assert "model_input_leaks" in failed(result)


def test_the_record_keeps_every_answerable_query_with_its_hit():
    record = gate.make_record(report(md=(6, 7)), recorded_at="2026-12-13T00:00:00Z", embedding_model="voyage-4")

    assert record["queries"]["md0"] == {"hit": True, "rank": 1}
    assert record["queries"]["md6"] == {"hit": False, "rank": None}
    assert record["embedding_model"] == "voyage-4" and record["record_version"] == 1


# 의도적으로 낮춘 fixture: 실제 코퍼스와 실제 검색 경로에서 한 형식의 정답을 어긋나게 만들면 관문이 실패한다(완료 조건).

@pytest.mark.django_db
def test_a_deliberately_lowered_md_fixture_fails_the_gate_on_the_real_path(world):
    data = dataset.load()
    config = retrieval.SearchConfig.current()
    honest = retrieval.evaluate(world, data, FakeEmbedder(), config)
    # md 질의 3건의 정답 문단을 코퍼스에 없는 글로 바꾼다(검색은 그대로이고 정답표만 낮춘다).
    lowered_cases = []
    broken = 0
    for case in data.cases:
        if case.category == "answerable" and case.format == "md" and broken < 3:
            case = replace(case, evidence=[dataset.Evidence(e.doc, e.version, e.format, "코퍼스에 없는 문장", e.locator) for e in case.evidence], alternates=[])
            broken += 1
        lowered_cases.append(case)
    lowered = replace(data, cases=lowered_cases)

    result = gate.check(retrieval.evaluate(world, lowered, FakeEmbedder(), config), previous=gate.make_record(honest))

    assert not result.passed
    assert "format_recall:md" in failed(result)
    assert "previous_record" in failed(result)  # 정직한 실행에서 적중했던 md 질의가 이제 빗나간다
