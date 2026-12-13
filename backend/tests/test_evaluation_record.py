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
    monkeypatch.setattr(recording, "make_voyage_embedder", lambda: called.append(1))

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"))

    assert called == [] and not (tmp_path / "x.jsonl.gz").exists()
    assert "tokens" in out and "--confirm-voyage-calls" in (error or "")
    assert SECRET not in out + err + (error or "")


def test_the_command_with_the_flag_calls_the_provider_and_never_prints_the_key(monkeypatch, settings, tmp_path):
    settings.VOYAGE_API_KEY = SECRET
    embedder, transport = stub_voyage()
    monkeypatch.setattr(recording, "make_voyage_embedder", lambda: embedder)

    out, err, error = run_command("--output", str(tmp_path / "x.jsonl.gz"), "--confirm-voyage-calls")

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
