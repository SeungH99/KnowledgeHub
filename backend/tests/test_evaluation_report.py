"""정적 리포트(이슈 18): 외부 자원 없는 HTML 한 파일. 질의별 기대 대 실제, 형식별 표, 직전 기록 비교, 벡터 단독 기준선, 탐침, 설정 비교, 생성 지표, 출처."""

import pytest

from evaluation import dataset, gate, report, retrieval
from library.embeddings.fake import FakeEmbedder
from tests.evaluation_helpers import module_world, world  # noqa: F401

PROVENANCE = {"commit": "abc1234", "date": "2026-12-13", "embedding": "fake-hash-1024 (가짜, 로컬 증명용)", "generation_model": "claude-sonnet-5-5", "command": "manage.py eval_retrieval --gate"}


@pytest.fixture
def results(world):
    data = dataset.load()
    base = retrieval.SearchConfig.current()
    honest = retrieval.evaluate(world, data, FakeEmbedder(), base)
    vector_only = retrieval.evaluate(world, data, FakeEmbedder(), base.replace(vector_only=True))
    previous = gate.make_record(honest)
    result = gate.check(honest, previous=previous)
    return {
        "provenance": PROVENANCE,
        "retrieval": {"report": honest, "vector_only": vector_only["summary"], "gate": result, "previous": previous, "model_input": {"checked": 60, "model_calls": 55, "leaks": []}},
    }


@pytest.mark.django_db
def test_the_report_is_one_html_file_without_scripts_or_external_assets(results):
    html = report.render(results)

    assert html.startswith("<!doctype html>")
    for banned in ("<script", "<link", "<img", "src=", "http://", "https://", "@import", "url("):
        assert banned not in html, banned


@pytest.mark.django_db
def test_the_report_lists_every_query_with_expected_and_actual_and_the_format_table(results):
    html = report.render(results)

    for case in dataset.load().cases:
        assert case.id in html
    assert "구매 규정 &gt; 제2장 발주 승인" in html  # 기대 위치(이스케이프된 라벨)
    assert "형식별 Recall@5" in html and ">md<" in html and ">pdf<" in html
    assert "직전 기록" in html and "벡터 단독" in html and "참고" in html
    assert "누출" in html and "탐침" in html and "후속 질문" in html


@pytest.mark.django_db
def test_the_report_states_the_gate_verdict_and_every_check(results):
    html = report.render(results)

    passed = results["retrieval"]["gate"].passed
    assert f'검색 평가 관문: <span class="{"ok" if passed else "bad"}">{"통과" if passed else "실패"}</span>' in html
    for check in results["retrieval"]["gate"].checks:
        assert check.name in html


@pytest.mark.django_db
def test_text_from_the_data_is_escaped(results):
    results["retrieval"]["report"]["cases"][0]["question"] = '<b onclick="x">질문</b> & 따옴표'

    html = report.render(results)

    assert "<b onclick" not in html and "&lt;b onclick=&quot;x&quot;&gt;" in html


def test_without_recorded_vectors_the_report_says_the_retrieval_gate_was_not_evaluated():
    html = report.render({"provenance": PROVENANCE, "retrieval": None})

    assert "녹화 벡터가 없어" in html and "평가하지 않았" in html


def test_the_report_always_carries_the_known_limits_and_provenance():
    html = report.render({"provenance": PROVENANCE, "retrieval": None})

    assert "같은 개발자" in html
    assert "abc1234" in html and "claude-sonnet-5-5" in html and "2026-12-13" in html


def test_sweep_and_generation_sections_appear_only_when_present():
    bare = report.render({"provenance": PROVENANCE, "retrieval": None})
    full = report.render(
        {
            "provenance": PROVENANCE,
            "retrieval": None,
            "sweep": {"markdown": "| chunk |\n| --- |\n| 400 |\n"},
            "generation": {"summary": {"calls": 3, "cost_usd": 0.01}, "proposals": {"daily_cap_usd": 1.5}},
        }
    )

    assert "<h2>설정 비교" not in bare and "<h2>생성 평가" not in bare
    assert "<h2>설정 비교" in full and "<h2>생성 평가" in full and "daily_cap_usd" in full
