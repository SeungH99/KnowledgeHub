"""검색 평가 관문 실행(이슈 18): CI가 부르는 `eval_retrieval --gate`의 본체. 단계 A(녹화 벡터 없음)와 단계 B(있음)의 동작, 불완전한 파일, 낮춘 fixture, 직전 기록 쓰기와 비교."""

import json
from dataclasses import replace
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from evaluation import dataset, record_plan, recording, runner
from library.embeddings import recorded
from library.embeddings.fake import FakeEmbedder
from tests.evaluation_helpers import module_world, world  # noqa: F401

pytestmark = pytest.mark.django_db

PLAN_SIZES = (800,)


@pytest.fixture(scope="module")
def data():
    return dataset.load()


@pytest.fixture
def fake_recording(tmp_path, data):
    """가짜 임베더로 만든 녹화 파일(재생 경로를 끝까지 확인하는 로컬 증명용이다. 진짜 벡터가 아니다)."""
    path = tmp_path / "recorded.jsonl.gz"
    recording.record(record_plan.build(data, PLAN_SIZES), FakeEmbedder(), path, recorded_at="2026-12-13T00:00:00Z")
    return path


def gate(tmp_path, recorded_path, **options):
    out = StringIO()
    options.setdefault("baseline_path", tmp_path / "baseline.json")
    result = runner.run_gate(recorded_path=recorded_path, results_dir=tmp_path / "results", out=out.write, **options)
    return result, out.getvalue()


def test_without_a_recorded_file_the_gate_is_skipped_with_an_explicit_notice_and_exits_zero(tmp_path):
    result, out = gate(tmp_path, tmp_path / "missing.jsonl.gz")

    assert result.exit_code == 0 and result.evaluated is False
    assert "NO RECORDED VECTORS YET" in out and "NOT evaluated" in out
    assert json.loads((tmp_path / "results" / "retrieval_gate.json").read_text(encoding="utf-8"))["evaluated"] is False


def test_a_recorded_file_that_misses_inputs_fails_the_job_and_names_what_to_re_record(tmp_path, data):
    path = tmp_path / "partial.jsonl.gz"
    plan = record_plan.build(data, PLAN_SIZES)
    recorded.write_file(path, model="voyage-4", entries=[("query", plan.queries[0], FakeEmbedder().embed_query(plan.queries[0]))], recorded_at="2026-12-13T00:00:00Z")

    result, out = gate(tmp_path, path)

    assert result.exit_code == 1 and result.evaluated is False
    assert "re-record needed" in out and "document" in out and "query" in out


def test_a_corrupt_recorded_file_fails_the_job(tmp_path):
    path = tmp_path / "bad.jsonl.gz"
    path.write_bytes(b"not gzip")

    result, out = gate(tmp_path, path)

    assert result.exit_code == 1 and "re-record" in out


def test_a_complete_recording_runs_the_whole_gate_writes_results_and_the_first_record(tmp_path, fake_recording, data):
    baseline = tmp_path / "baseline.json"

    result, out = gate(tmp_path, fake_recording, write_record=True, embedding_label="fake (local proof)")

    assert result.evaluated is True
    payload = json.loads((tmp_path / "results" / "retrieval_gate.json").read_text(encoding="utf-8"))
    assert payload["evaluated"] is True and set(payload) >= {"provenance", "report", "vector_only", "gate", "model_input"}
    assert payload["model_input"]["checked"] == 60 and payload["model_input"]["leaks"] == []
    assert {c["name"] for c in payload["gate"]["checks"]} >= {"overall_recall", "format_recall:md", "previous_record", "leaks", "model_input_leaks"}
    assert "Recall@5" in out
    if result.passed:
        assert baseline.exists() and json.loads(baseline.read_text(encoding="utf-8"))["record_version"] == 1


def test_a_second_gate_run_over_the_same_world_passes_against_the_record_the_first_wrote(tmp_path, fake_recording, world, monkeypatch):
    # 가짜 임베더의 벡터는 무작위 동점이 많아 정답 청크가 상위 5위 경계에 놓일 수 있고, 세계를 새로 만들 때마다(청크 ID가 새로 정해짐) 적중이 달라질 수 있다.
    # 이 시험은 직전 기록 비교의 동작을 보므로 같은 세계로 두 번 돈다(세계를 만드는 경로는 위 시험이 본다). 첫 실행의 통과 여부는 가짜 벡터의 Recall이라 따지지 않는다.
    monkeypatch.setattr("evaluation.world.build_world", lambda embedder, **options: world)
    baseline = tmp_path / "baseline.json"

    first, _ = gate(tmp_path, fake_recording, write_record=True, force_record=True)
    assert first.evaluated and baseline.exists()
    second, _ = gate(tmp_path, fake_recording)

    checks = {c["name"]: c for c in json.loads((tmp_path / "results" / "retrieval_gate.json").read_text(encoding="utf-8"))["gate"]["checks"]}
    assert "previous_record" in checks and not checks["previous_record"]["skipped"] and checks["previous_record"]["ok"]
    assert second.exit_code == first.exit_code


def test_a_lowered_fixture_makes_the_job_fail_against_the_previous_record(tmp_path, fake_recording, data, world, monkeypatch):
    monkeypatch.setattr("evaluation.world.build_world", lambda embedder, **options: world)  # 세계 만들기는 위 시험이 이미 확인했다. 여기서는 관문 판정만 본다
    first, _ = gate(tmp_path, fake_recording, write_record=True, force_record=True)
    assert first.evaluated
    broken, count = [], 0
    for case in data.cases:
        if case.category == "answerable" and case.format == "txt" and count < 4:
            case = replace(case, evidence=[dataset.Evidence(e.doc, e.version, e.format, "코퍼스에 없는 문장", e.locator) for e in case.evidence], alternates=[])
            count += 1
        broken.append(case)

    result, out = gate(tmp_path, fake_recording, data=replace(data, cases=broken))

    assert result.exit_code == 1 and result.passed is False
    assert "format_recall:txt" in out and "FAIL" in out


def test_the_command_exits_nonzero_when_the_gate_fails_and_zero_when_skipped(tmp_path, settings):
    settings.EMBEDDING_RECORDED_FILE = str(tmp_path / "missing.jsonl.gz")
    out = StringIO()

    call_command("eval_retrieval", "--gate", "--results-dir", str(tmp_path / "r"), "--baseline", str(tmp_path / "b.json"), stdout=out)

    assert "NO RECORDED VECTORS YET" in out.getvalue()
    bad = tmp_path / "bad.jsonl.gz"
    bad.write_bytes(b"x")
    with pytest.raises(CommandError):
        call_command("eval_retrieval", "--gate", "--recorded-file", str(bad), "--results-dir", str(tmp_path / "r"), "--baseline", str(tmp_path / "b.json"), stdout=out)


def test_the_report_of_a_skipped_gate_says_it_was_not_evaluated(tmp_path):
    gate(tmp_path, tmp_path / "missing.jsonl.gz")

    path = runner.render_report(tmp_path / "results", tmp_path / "report" / "index.html")

    html = path.read_text(encoding="utf-8")
    assert "녹화 벡터가 없어" in html and "평가하지 않았" in html and "<script" not in html


class _VoyageNamed(FakeEmbedder):
    """진짜 모델 이름(voyage-4)으로 녹화한 파일처럼 보이게 하는 로컬 증명용 임베더. 벡터는 가짜다."""

    model_key = "voyage-4"


def _config_tau(tmp_path):
    payload = json.loads((tmp_path / "results" / "retrieval_gate.json").read_text(encoding="utf-8"))
    return payload["report"]["config"]["tau"]


def test_the_gate_judges_with_the_tau_of_the_recorded_model_whatever_the_stack_backend(tmp_path, data, settings):
    # 이슈 42: CI 스택은 가짜 백엔드(settings.EVIDENCE_TAU 없음)로 떠 있어도 관문은 녹화 모델의 τ로 판정한다.
    settings.EVIDENCE_TAU = None
    path = tmp_path / "voyage-named.jsonl.gz"
    recording.record(record_plan.build(data, PLAN_SIZES), _VoyageNamed(), path, recorded_at="2026-12-13T00:00:00Z")

    gate(tmp_path, path)

    assert _config_tau(tmp_path) == 0.42


def test_a_recording_of_the_uncalibrated_fake_embedder_has_no_tau(tmp_path, fake_recording, settings):
    settings.EVIDENCE_TAU = 0.42

    gate(tmp_path, fake_recording)

    assert _config_tau(tmp_path) is None


def test_the_keyword_diagnosis_option_writes_the_per_question_table_next_to_the_gate_result(tmp_path, fake_recording, world, monkeypatch):
    monkeypatch.setattr("evaluation.world.build_world", lambda embedder, **options: world)

    result, out = gate(tmp_path, fake_recording, diagnose_keywords=True)

    assert result.evaluated is True
    rows = json.loads((tmp_path / "results" / "keyword_diagnosis.json").read_text(encoding="utf-8"))
    assert [row["id"] for row in rows][:2] == ["A01", "A02"] and len(rows) == 20
    assert "| A01 |" in (tmp_path / "results" / "keyword_diagnosis.md").read_text(encoding="utf-8")
    assert "| A01 |" in out


def test_without_the_option_no_diagnosis_file_is_written(tmp_path, fake_recording, world, monkeypatch):
    monkeypatch.setattr("evaluation.world.build_world", lambda embedder, **options: world)

    gate(tmp_path, fake_recording)

    assert not (tmp_path / "results" / "keyword_diagnosis.json").exists()
