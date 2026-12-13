"""녹화 계획과 녹화 명령(이슈 18). 사용자가 진짜 키로 한 번 돌리면 모든 비교 설정이 쓸 벡터가 파일 하나에 담긴다. 이 시험은 네트워크를 쓰지 않는다(가짜 임베더, 가짜 전송)."""

import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from evaluation import dataset, record_plan, recording, retrieval, world as world_module
from library import embeddings
from library.embeddings import recorded
from library.embeddings.fake import FakeEmbedder
from library.embeddings.voyage import VoyageEmbedder

SECRET = "sk-live-NOT-A-REAL-KEY-98765"


@pytest.fixture(scope="module")
def data():
    return dataset.load()


@pytest.fixture(scope="module")
def plan(data):
    return record_plan.build(data)


def test_the_plan_lists_every_chunk_text_of_every_compared_chunk_size_and_every_query(plan, data):
    assert plan.sizes == record_plan.DEFAULT_SIZES == (400, 800, 1200)
    assert all(count > 20 for count in plan.per_size.values())
    assert len(plan.documents) == len(set(plan.documents))
    questions = {c.question for c in data.cases} | {p.question for p in data.probes}
    assert questions <= set(plan.queries)
    for follow in data.followups:
        assert follow.question in plan.queries
        assert f"{follow.question} {follow.history[-1].question}" in plan.queries
    assert plan.per_size[400] > plan.per_size[800] > plan.per_size[1200]


def test_the_estimate_counts_texts_characters_requests_and_a_token_range(plan):
    estimate = plan.estimate()

    assert estimate["document_texts"] == len(plan.documents) and estimate["query_texts"] == len(plan.queries)
    assert estimate["characters"] == sum(len(recorded.embedding_input(t)) for t in plan.documents + plan.queries)
    assert 0 < estimate["tokens_low"] < estimate["tokens_high"]
    assert estimate["requests"] >= 2


def test_the_plan_is_deterministic_and_changes_when_a_query_changes(data):
    first = record_plan.build(data)
    second = record_plan.build(data)

    assert first.digest() == second.digest()
    assert record_plan.build(data, sizes=(400, 800)).digest() != first.digest()


@pytest.mark.django_db
def test_a_recording_of_the_plan_covers_everything_the_evaluation_asks_for_at_every_size(tmp_path, data, plan):
    path = tmp_path / "plan.jsonl.gz"
    recording.record(plan, FakeEmbedder(), path, recorded_at="2026-12-13T00:00:00Z")
    replay = recorded.RecordedEmbedder.load(path)
    assert replay.missing(plan.inputs()) == []

    for size in plan.sizes:
        world = world_module.build_world(replay, max_chars=size)
        report = retrieval.evaluate(world, data, replay, retrieval.SearchConfig.current().replace(chunk_max_chars=size))
        assert report["summary"]["answerable_total"] == 20  # RecordedVectorMissing 없이 끝났다


def test_changing_the_corpus_text_after_recording_makes_the_replay_fail_with_the_missing_list(tmp_path, plan):
    path = tmp_path / "plan.jsonl.gz"
    recording.record(plan, FakeEmbedder(), path, recorded_at="2026-12-13T00:00:00Z")
    replay = recorded.RecordedEmbedder.load(path)

    missing = replay.missing([("document", "코퍼스가 바뀌어 새로 생긴 청크"), *plan.inputs()[:3]])

    assert missing == [("document", "코퍼스가 바뀌어 새로 생긴 청크")]
    with pytest.raises(recorded.RecordedVectorMissing, match="re-record"):
        replay.embed_documents(["코퍼스가 바뀌어 새로 생긴 청크"])


class StubTransport:
    def __init__(self):
        self.requests = []

    def __call__(self, url, headers, body, timeout):
        payload = json.loads(body)
        self.requests.append((payload["input_type"], len(payload["input"]), headers["Authorization"]))
        rows = [{"index": i, "embedding": [1.0] + [0.0] * (embeddings.DIMENSIONS - 1)} for i, _ in enumerate(payload["input"])]
        return 200, json.dumps({"data": rows, "usage": {"total_tokens": 1}}).encode()


def stub_voyage():
    transport = StubTransport()
    return VoyageEmbedder(api_key=SECRET, endpoint="https://stub.example.test", model="voyage-4", transport=transport), transport


def test_recording_with_the_voyage_client_batches_documents_and_queries_by_input_type(tmp_path, plan):
    embedder, transport = stub_voyage()

    summary = recording.record(plan, embedder, tmp_path / "v.jsonl.gz", recorded_at="2026-12-13T00:00:00Z")

    kinds = {kind for kind, _, _ in transport.requests}
    assert kinds == {"document", "query"}
    assert sum(n for kind, n, _ in transport.requests if kind == "document") == len(plan.documents)
    assert sum(n for kind, n, _ in transport.requests if kind == "query") == len(plan.queries)
    assert summary["model"] == "voyage-4" and summary["count"] == len(plan.documents) + len(plan.queries)
    assert recorded.RecordedEmbedder.load(tmp_path / "v.jsonl.gz").model_key == "voyage-4"


def run_command(*args):
    out, err = StringIO(), StringIO()
    try:
        call_command("record_embeddings", *args, stdout=out, stderr=err)
    except CommandError as error:
        return out.getvalue(), err.getvalue(), str(error)
    return out.getvalue(), err.getvalue(), None


def test_the_command_prints_the_estimate_and_makes_no_call_without_the_confirm_flag(monkeypatch, settings, tmp_path):
    settings.VOYAGE_API_KEY = SECRET
    called = []
    monkeypatch.setattr(recording, "make_voyage_embedder", lambda **options: called.append(1))

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"))

    assert called == [] and not (tmp_path / "x.jsonl.gz").exists()
    assert "tokens" in out and "--confirm-voyage-calls" in (error or "")
    assert SECRET not in out + err + (error or "")


def test_the_command_with_the_flag_calls_the_provider_and_never_prints_the_key(monkeypatch, settings, tmp_path):
    settings.VOYAGE_API_KEY = SECRET
    embedder, transport = stub_voyage()
    monkeypatch.setattr(recording, "make_voyage_embedder", lambda **options: embedder)

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"), "--confirm-voyage-calls", "--pause-seconds", "0")

    assert error is None and (tmp_path / "x.jsonl.gz").exists() and transport.requests
    assert SECRET not in out + err
    assert "x.jsonl.gz" in out


def test_without_a_voyage_key_the_command_refuses_before_any_call(settings, tmp_path):
    settings.VOYAGE_API_KEY = ""

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"), "--confirm-voyage-calls")

    assert "VOYAGE_API_KEY" in (error or "") and not (tmp_path / "x.jsonl.gz").exists()


def test_the_fake_provider_option_writes_a_clearly_labelled_local_proof_file(tmp_path):
    out, err, error = run_command("--provider", "fake", "--output", str(tmp_path / "f.jsonl.gz"))

    assert error is None
    assert "fake" in out.lower() and "local proof" in out.lower()
    assert recorded.RecordedEmbedder.load(tmp_path / "f.jsonl.gz").model_key == FakeEmbedder.model_key


# 속도 조절 옵션(이슈 18): 첫 실제 실행이 HTTP 429로 실패한 뒤 넣었다.

class Throttling:
    """처음 N번 요청을 429로 거절하는 가짜 전송. 받은 요청의 글 수와 input_type을 적는다."""

    def __init__(self, reject_first=0, detail="Rate limit exceeded: 3 RPM and 10K TPM"):
        self.requests, self.reject_first, self.detail = [], reject_first, detail

    def __call__(self, url, headers, body, timeout):
        payload = json.loads(body)
        self.requests.append((payload["input_type"], len(payload["input"]), sum(len(t) for t in payload["input"])))
        if len(self.requests) <= self.reject_first:
            return 429, json.dumps({"detail": self.detail}).encode()
        rows = [{"index": i, "embedding": [1.0] + [0.0] * (embeddings.DIMENSIONS - 1)} for i, _ in enumerate(payload["input"])]
        return 200, json.dumps({"data": rows, "usage": {"total_tokens": 1}}).encode()


def throttled_voyage(monkeypatch, transport):
    """운영 설정 값(재시도 1회 등)을 그대로 두고 전송만 가짜로 바꾼 클라이언트를 만든다. 명령이 넘기는 인자(max_retries, 배치 상한)를 그대로 따른다."""

    def make(max_retries=None, batch_max_texts=None, batch_max_chars=None):
        return VoyageEmbedder(
            api_key=SECRET, endpoint="https://stub.example.test", model="voyage-4", transport=transport, sleep=lambda s: None,
            max_retries=1 if max_retries is None else max_retries, batch_max_texts=batch_max_texts or 128, batch_max_chars=batch_max_chars or 200_000,
        )

    monkeypatch.setattr(recording, "make_voyage_embedder", make)
    monkeypatch.setattr(recording, "sleep", lambda seconds: None)


def test_the_estimate_shows_the_new_batch_count_and_the_expected_time_of_the_pauses(monkeypatch, settings, tmp_path):
    settings.VOYAGE_API_KEY = SECRET

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"), "--batch-max-chars", "8000", "--pause-seconds", "21")

    assert "--confirm-voyage-calls" in (error or "")
    assert "배치" in out and "예상 시간" in out and "21초" in out
    assert not (tmp_path / "x.jsonl.gz").exists()


def test_the_batch_options_make_smaller_requests_and_the_progress_lines_are_printed(monkeypatch, settings, tmp_path):
    settings.VOYAGE_API_KEY = SECRET
    transport = Throttling()
    throttled_voyage(monkeypatch, transport)

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"), "--confirm-voyage-calls", "--batch-max-chars", "3000", "--batch-max-texts", "5", "--pause-seconds", "0")

    assert error is None
    assert all(texts <= 5 and chars <= 3000 or texts == 1 for _, texts, chars in transport.requests)
    assert len(transport.requests) > 40 and "[1/" in out and "누적" in out


def test_a_429_is_waited_out_with_the_operational_retry_off_and_the_provider_explanation_is_shown_without_the_key(monkeypatch, settings, tmp_path):
    settings.VOYAGE_API_KEY = SECRET
    transport = Throttling(reject_first=1)
    throttled_voyage(monkeypatch, transport)

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"), "--confirm-voyage-calls", "--pause-seconds", "0")

    assert error is None
    assert transport.requests[0] == transport.requests[1]  # 429 뒤 같은 배치를 한 번만 다시 보냈다(운영 재시도가 끼지 않았다)
    assert "HTTP 429" in out and "Rate limit exceeded: 3 RPM and 10K TPM" in out and SECRET not in out + err


def test_a_429_that_never_clears_stops_with_the_explanation_a_partial_file_and_the_resume_hint_then_resume_finishes(monkeypatch, settings, tmp_path):
    settings.VOYAGE_API_KEY = SECRET
    output = tmp_path / "x.jsonl.gz"
    transport = Throttling(reject_first=10_000)
    throttled_voyage(monkeypatch, transport)

    out, err, error = run_command("--output", str(output), "--confirm-voyage-calls", "--pause-seconds", "0", "--max-rate-limit-retries", "1")

    assert "429" in error and "Rate limit exceeded: 3 RPM" in error and "--resume" in error and SECRET not in out + err + error
    assert not output.exists()

    transport = Throttling()
    throttled_voyage(monkeypatch, transport)
    out, err, error = run_command("--output", str(output), "--confirm-voyage-calls", "--pause-seconds", "0", "--resume")

    assert error is None and output.exists() and not recording.partial_path(output).exists()


def test_a_first_resume_with_no_partial_file_just_starts_from_the_beginning(monkeypatch, settings, tmp_path):
    settings.VOYAGE_API_KEY = SECRET
    throttled_voyage(monkeypatch, Throttling())

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"), "--confirm-voyage-calls", "--pause-seconds", "0", "--resume")

    assert error is None and (tmp_path / "x.jsonl.gz").exists()


@pytest.mark.parametrize("option", ["--batch-max-chars", "--batch-max-texts", "--max-rate-limit-retries"])
def test_the_pacing_numbers_must_be_positive_and_the_waits_not_negative(option, tmp_path):
    out, err, error = run_command("--provider", "fake", "--output", str(tmp_path / "x.jsonl.gz"), option, "0")
    assert error is not None and "1 이상" in error

    out, err, error = run_command("--provider", "fake", "--output", str(tmp_path / "x.jsonl.gz"), "--pause-seconds", "-1")
    assert error is not None and "0 이상" in error


def test_the_fake_provider_does_not_wait_between_batches(tmp_path, monkeypatch):
    waited = []
    monkeypatch.setattr(recording, "sleep", waited.append)

    out, err, error = run_command("--provider", "fake", "--output", str(tmp_path / "f.jsonl.gz"))

    assert error is None and waited == []
