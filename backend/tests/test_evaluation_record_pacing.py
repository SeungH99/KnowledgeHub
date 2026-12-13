"""녹화 속도 조절(이슈 18): 배치를 작게 나누고 배치 사이를 쉬며 429면 기다렸다 같은 배치를 다시 보내고, 중간에 실패해도 받은 벡터를 부분 파일에 남겨 --resume으로 잇는다.

운영 `VoyageEmbedder`의 기본 동작(재시도 1회, 백오프 1초)은 바꾸지 않는다. 이 시험은 가짜 임베더와 가짜 sleep만 쓰고 네트워크를 쓰지 않는다.
"""

import math

import pytest

from evaluation import dataset, record_plan, recording
from library import embeddings
from library.embeddings import recorded
from library.embeddings.errors import EmbeddingFailed


@pytest.fixture(scope="module")
def plan():
    return record_plan.build(dataset.load(), (400,))


def vector_of(text):
    seed = sum(map(ord, text)) % 997 + 1
    values = [math.sin(seed * (i + 1)) for i in range(embeddings.DIMENSIONS)]
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values]


class Scripted:
    """호출마다 (종류, 글 목록)을 적고, failures[호출 번호]에 예외가 있으면 던진다."""

    model_key = "voyage-4"

    def __init__(self, failures=None):
        self.calls = []
        self.failures = failures or {}

    def _go(self, kind, texts):
        index = len(self.calls)
        self.calls.append((kind, list(texts)))
        failure = self.failures.get(index)
        if failure is not None:
            raise failure
        return [vector_of(text) for text in texts]

    def embed_documents(self, texts, heartbeat=None):
        return self._go("document", texts)

    def embed_queries(self, texts):
        return self._go("query", texts)


def rate_limited(detail="Rate limit exceeded"):
    error = EmbeddingFailed("임베딩 공급자가 HTTP 429로 거절했습니다.")
    error.status_code, error.provider_detail = 429, detail
    return error


def server_error():
    error = EmbeddingFailed("임베딩 공급자가 HTTP 500로 거절했습니다.")
    error.status_code, error.provider_detail = 500, None
    return error


PACING = recording.Pacing(batch_max_chars=8_000, batch_max_texts=128, pause_seconds=21, rate_limit_wait_seconds=60, max_rate_limit_retries=5)


def run(plan, embedder, output, *, pacing=PACING, sleeps=None, lines=None, **options):
    sleeps = [] if sleeps is None else sleeps
    lines = [] if lines is None else lines
    return recording.record(plan, embedder, output, pacing=pacing, sleep=sleeps.append, progress=lines.append, recorded_at="2026-12-13T00:00:00Z", **options)


# 배치 나누기

def test_batches_respect_the_character_and_text_limits_keep_the_order_and_give_a_long_text_its_own_batch():
    texts = ["가" * 3000, "나" * 3000, "다" * 3000, "라" * 20_000, "마", "바"]

    result = recording.batches(texts, recording.Pacing(batch_max_chars=7_000, batch_max_texts=2, pause_seconds=0, rate_limit_wait_seconds=0, max_rate_limit_retries=0), text_max_chars=8_000)

    # 글 하나는 임베딩 입력 상한(8,000자)에서 잘리므로 20,000자 글은 8,000자로 세고 혼자 한 배치다
    assert [[len(t) for t in batch] for batch in result] == [[3000, 3000], [3000], [20_000], [1, 1]]
    assert [t for batch in result for t in batch] == texts


def test_the_default_pacing_is_small_and_slow_and_documented():
    assert (PACING.batch_max_chars, PACING.pause_seconds, PACING.rate_limit_wait_seconds, PACING.max_rate_limit_retries) == (8_000, 21, 60, 5)
    assert recording.Pacing() == PACING


# 속도 조절

def test_every_batch_is_a_separate_call_within_the_limits_with_a_pause_between_batches_only(plan, tmp_path):
    embedder, sleeps, lines = Scripted(), [], []

    run(plan, embedder, tmp_path / "v.jsonl.gz", sleeps=sleeps, lines=lines)

    assert len(embedder.calls) > 5
    assert all(sum(len(recorded.embedding_input(t)) for t in texts) <= 8_000 or len(texts) == 1 for _, texts in embedder.calls)
    assert [kind for kind, _ in embedder.calls] == ["document"] * sum(1 for kind, _ in embedder.calls if kind == "document") + ["query"] * sum(1 for kind, _ in embedder.calls if kind == "query")
    assert sleeps == [21] * (len(embedder.calls) - 1)  # 첫 배치 앞과 마지막 배치 뒤에는 쉬지 않는다
    assert recorded.RecordedEmbedder.load(tmp_path / "v.jsonl.gz").missing(plan.inputs()) == []


def test_each_batch_prints_progress_with_its_number_the_total_and_the_characters_sent_so_far(plan, tmp_path):
    embedder, lines = Scripted(), []

    run(plan, embedder, tmp_path / "v.jsonl.gz", lines=lines)

    batch_lines = [line for line in lines if line.startswith("[")]
    total = len(embedder.calls)
    assert len(batch_lines) == total
    assert batch_lines[0].startswith(f"[1/{total}] document") and batch_lines[-1].startswith(f"[{total}/{total}] query")
    sent = sum(len(recorded.embedding_input(t)) for t in plan.documents + plan.queries)
    assert f"누적 {sent:,}/{sent:,}자" in batch_lines[-1]


def test_a_429_waits_and_resends_the_same_batch_then_goes_on(plan, tmp_path):
    embedder, sleeps = Scripted(failures={2: rate_limited()}), []

    run(plan, embedder, tmp_path / "v.jsonl.gz", sleeps=sleeps)

    assert embedder.calls[2] == embedder.calls[3]  # 같은 배치를 다시 보냈다
    assert 60 in sleeps and sleeps.count(60) == 1
    assert recorded.RecordedEmbedder.load(tmp_path / "v.jsonl.gz").missing(plan.inputs()) == []


def test_a_429_that_never_clears_fails_after_the_configured_retries_and_keeps_what_was_received(plan, tmp_path):
    always = {i: rate_limited("Rate limit exceeded: 3 RPM") for i in range(2, 40)}
    embedder, sleeps = Scripted(failures=always), []
    output = tmp_path / "v.jsonl.gz"

    with pytest.raises(recording.RecordingFailed) as caught:
        run(plan, embedder, output, sleeps=sleeps, pacing=recording.Pacing(8_000, 128, 21, 60, 2))

    assert sleeps.count(60) == 2  # 다시 보내기 2번
    message = str(caught.value)
    assert "429" in message and "Rate limit exceeded: 3 RPM" in message and "--resume" in message
    assert not output.exists()
    partial = recorded.RecordedEmbedder.load(recording.partial_path(output))
    assert partial.count == len(embedder.calls[0][1]) + len(embedder.calls[1][1])  # 앞의 두 배치만 받았다


def test_a_failure_other_than_429_is_not_retried_and_still_saves_the_partial_file(plan, tmp_path):
    embedder, sleeps = Scripted(failures={1: server_error()}), []
    output = tmp_path / "v.jsonl.gz"

    with pytest.raises(recording.RecordingFailed, match="500"):
        run(plan, embedder, output, sleeps=sleeps)

    assert 60 not in sleeps and len(embedder.calls) == 2
    assert recorded.RecordedEmbedder.load(recording.partial_path(output)).count == len(embedder.calls[0][1])


def test_resume_sends_only_the_missing_inputs_and_the_finished_file_equals_an_uninterrupted_run(plan, tmp_path):
    output = tmp_path / "v.jsonl.gz"
    with pytest.raises(recording.RecordingFailed):
        run(plan, Scripted(failures={3: server_error()}), output)
    resumed = Scripted()

    summary = run(plan, resumed, output, resume=True)

    already = recorded.RecordedEmbedder.load(recording.partial_path(output)) if recording.partial_path(output).exists() else None
    assert already is None  # 끝나면 부분 파일을 지운다
    first_texts = {t for _, texts in resumed.calls for t in texts}
    assert len(first_texts) < len(plan.documents) + len(plan.queries)  # 받아 둔 것은 다시 보내지 않았다
    clean = tmp_path / "clean.jsonl.gz"
    run(plan, Scripted(), clean)
    a, b = recorded.RecordedEmbedder.load(output), recorded.RecordedEmbedder.load(clean)
    assert a.count == b.count == summary["count"]
    assert all(a.embed_documents([t]) == b.embed_documents([t]) for t in plan.documents[:5])


def test_a_partial_file_of_another_plan_or_model_is_not_used(plan, tmp_path):
    output = tmp_path / "v.jsonl.gz"
    with pytest.raises(recording.RecordingFailed):
        run(plan, Scripted(failures={2: server_error()}), output)
    other_plan = record_plan.build(dataset.load(), (800,))
    embedder, lines = Scripted(), []

    run(other_plan, embedder, output, resume=True, lines=lines)

    assert any("부분 파일을 쓰지 않" in line for line in lines)
    sent = {t for _, texts in embedder.calls for t in texts}
    assert sent == set(other_plan.documents) | set(other_plan.queries)  # 처음부터 보냈다


def test_the_partial_file_is_always_float32_and_names_the_plan_so_a_half_precision_final_does_not_lose_it_twice(plan, tmp_path):
    output = tmp_path / "v.jsonl.gz"
    with pytest.raises(recording.RecordingFailed):
        run(plan, Scripted(failures={2: server_error()}), output, dtype="f16")

    partial = recorded.RecordedEmbedder.load(recording.partial_path(output))
    assert partial.header["dtype"] == "f32" and partial.header["plan_sha256"] == plan.digest()


def test_without_resume_an_old_partial_file_is_replaced_not_mixed_in(plan, tmp_path):
    output = tmp_path / "v.jsonl.gz"
    with pytest.raises(recording.RecordingFailed):
        run(plan, Scripted(failures={2: server_error()}), output)
    fresh = Scripted()

    run(plan, fresh, output)

    assert {t for _, texts in fresh.calls for t in texts} == set(plan.documents) | set(plan.queries)


def test_the_estimate_line_shows_the_batch_count_and_the_time_of_the_pauses(plan):
    estimate = recording.estimate(plan, PACING)

    assert estimate["batches"] == len(recording.batches(plan.documents, PACING, 8_000)) + len(recording.batches(plan.queries, PACING, 8_000))
    assert estimate["pause_seconds_total"] == (estimate["batches"] - 1) * 21
