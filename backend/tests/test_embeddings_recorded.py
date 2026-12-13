"""녹화 벡터 임베딩(KH_EMBEDDING_BACKEND=recorded, 이슈 18). 진짜 공급자에서 한 번 받아 저장소에 둔 벡터를 CI가 다시 재생한다.

규칙: 키는 (모델, input_type, 입력 글 sha256)이고 없는 키는 조용히 가짜로 대신하지 않고 크게 실패한다(가짜로 대신하면 관문이 거짓이 된다).
이 시험은 네트워크를 쓰지 않는다.
"""

import gzip
import json
import math

import pytest
from django.core.exceptions import ImproperlyConfigured

from library import embeddings
from library.embeddings import backend, recorded
from library.embeddings.fake import FakeEmbedder


def unit(seed, size=embeddings.DIMENSIONS):
    vector = [math.sin(seed * (index + 1)) for index in range(size)]
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector]


def write(path, entries, **options):
    recorded.write_file(path, model="voyage-4", entries=entries, recorded_at="2026-12-13T00:00:00Z", **options)
    return path


def test_a_recorded_vector_comes_back_for_the_same_text_and_input_type(tmp_path):
    vector = unit(1)
    path = write(tmp_path / "v.jsonl.gz", [("document", "발주 승인은 구매팀장이 한다.", vector)])

    embedder = recorded.RecordedEmbedder.load(path)

    assert embedder.model_key == "voyage-4"
    assert embedder.embed_documents(["발주 승인은 구매팀장이 한다."]) == [pytest.approx(vector, abs=1e-6)]


def test_document_and_query_vectors_of_the_same_text_are_kept_apart(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "같은 글", unit(1)), ("query", "같은 글", unit(2))])

    embedder = recorded.RecordedEmbedder.load(path)

    assert embedder.embed_documents(["같은 글"])[0] == pytest.approx(unit(1), abs=1e-6)
    assert embedder.embed_query("같은 글") == pytest.approx(unit(2), abs=1e-6)


def test_a_text_that_was_never_recorded_fails_loudly_and_asks_to_re_record(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "기록한 글", unit(1))])
    embedder = recorded.RecordedEmbedder.load(path)

    with pytest.raises(recorded.RecordedVectorMissing) as caught:
        embedder.embed_query("기록하지 않은 질문")

    assert "re-record" in str(caught.value)
    assert "기록하지 않은 질문" not in str(caught.value)  # 글 자체가 아니라 요약만 싣는다


def test_a_text_recorded_only_as_a_document_is_missing_as_a_query(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "문서로만", unit(1))])

    with pytest.raises(recorded.RecordedVectorMissing):
        recorded.RecordedEmbedder.load(path).embed_query("문서로만")


def test_the_key_is_the_sha256_of_the_exact_input_text(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "공백 하나 차이", unit(1))])

    with pytest.raises(recorded.RecordedVectorMissing):
        recorded.RecordedEmbedder.load(path).embed_documents(["공백  하나 차이"])


def test_a_text_longer_than_the_provider_limit_is_keyed_by_the_part_that_would_be_sent(tmp_path, settings):
    settings.EMBEDDING_TEXT_MAX_CHARS = 10
    long_text = "가" * 10 + "나" * 50
    path = write(tmp_path / "v.jsonl.gz", [("document", long_text, unit(3))])

    assert recorded.RecordedEmbedder.load(path).embed_documents(["가" * 10 + "다" * 5])[0] == pytest.approx(unit(3), abs=1e-6)


def test_the_half_precision_option_makes_a_smaller_file_that_still_matches(tmp_path):
    entries = [("document", f"글 {index}", unit(index + 1)) for index in range(6)]
    full = write(tmp_path / "full.jsonl.gz", entries)
    half = write(tmp_path / "half.jsonl.gz", entries, dtype="f16")

    assert half.stat().st_size < full.stat().st_size
    got = recorded.RecordedEmbedder.load(half).embed_documents(["글 2"])[0]
    assert got == pytest.approx(unit(3), abs=2e-3)


def test_writing_twice_gives_the_same_bytes_and_ignores_duplicates(tmp_path):
    entries = [("query", "나", unit(2)), ("document", "가", unit(1)), ("document", "가", unit(1))]
    first = write(tmp_path / "a.jsonl.gz", entries).read_bytes()
    second = write(tmp_path / "b.jsonl.gz", list(reversed(entries))).read_bytes()

    assert first == second
    assert recorded.RecordedEmbedder.load(tmp_path / "a.jsonl.gz").count == 2


def test_the_header_names_the_model_dimension_count_and_dtype(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "가", unit(1))])

    with gzip.open(path, "rt", encoding="utf-8") as handle:
        header = json.loads(handle.readline())

    assert header == {
        "kh_recorded_embeddings": 1,
        "model": "voyage-4",
        "dimensions": embeddings.DIMENSIONS,
        "dtype": "f32",
        "count": 1,
        "recorded_at": "2026-12-13T00:00:00Z",
    }


def test_a_file_with_the_wrong_dimension_or_format_version_is_refused(tmp_path):
    bad = tmp_path / "bad.jsonl.gz"
    with gzip.open(bad, "wt", encoding="utf-8") as handle:
        handle.write(json.dumps({"kh_recorded_embeddings": 9, "model": "voyage-4", "dimensions": 1024, "dtype": "f32", "count": 0}) + "\n")

    with pytest.raises(recorded.RecordedFileError):
        recorded.RecordedEmbedder.load(bad)


def test_a_vector_of_the_wrong_length_is_refused_when_writing(tmp_path):
    with pytest.raises(recorded.RecordedFileError):
        write(tmp_path / "v.jsonl.gz", [("document", "가", [0.1, 0.2])])


def test_a_truncated_file_is_refused_instead_of_replayed_partly(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "가", unit(1)), ("document", "나", unit(2))])
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("\n".join(lines[:-1]) + "\n")

    with pytest.raises(recorded.RecordedFileError, match="count"):
        recorded.RecordedEmbedder.load(path)


def test_the_recorded_backend_reads_the_configured_file(settings, tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "가", unit(1))])
    settings.EMBEDDING_BACKEND = "recorded"
    settings.EMBEDDING_RECORDED_FILE = str(path)

    embedder = backend.get_embedder()

    assert isinstance(embedder, recorded.RecordedEmbedder) and embedder.model_key == "voyage-4"


def test_the_recorded_backend_without_its_file_refuses_to_start_and_never_becomes_the_fake(settings, tmp_path):
    settings.EMBEDDING_BACKEND = "recorded"
    settings.EMBEDDING_RECORDED_FILE = str(tmp_path / "missing.jsonl.gz")

    with pytest.raises(ImproperlyConfigured, match="re-record|record_embeddings"):
        backend.get_embedder()


def test_a_missing_key_never_falls_back_to_the_fake_vector(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "가", unit(1))])
    embedder = recorded.RecordedEmbedder.load(path)

    with pytest.raises(recorded.RecordedVectorMissing):
        embedder.embed_documents(["가", "없는 글"])
    assert FakeEmbedder().embed_query("없는 글")  # 가짜는 늘 벡터를 주지만 재생기는 그 길로 가지 않는다


def test_missing_keys_can_be_listed_before_running(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "가", unit(1))])
    embedder = recorded.RecordedEmbedder.load(path)

    missing = embedder.missing([("document", "가"), ("document", "나"), ("query", "가")])

    assert missing == [("document", "나"), ("query", "가")]


def test_the_loaded_embedder_knows_when_the_file_was_recorded(tmp_path):
    path = write(tmp_path / "v.jsonl.gz", [("document", "가", unit(1))])

    assert recorded.RecordedEmbedder.load(path).recorded_at == "2026-12-13T00:00:00Z"
