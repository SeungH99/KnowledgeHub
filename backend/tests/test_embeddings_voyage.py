"""Voyage 임베딩 클라이언트. HTTP 계층만 가짜로 바꾸고(네트워크 호출 없음) 요청 모양, 배치, 재시도, 실패 대응을 확인한다.

요청 모양의 근거: Voyage AI 문서 Text Embeddings API(https://docs.voyageai.com/reference/embeddings-api)와
Anthropic 임베딩 안내(https://platform.claude.com/docs/en/build-with-claude/embeddings)의 Atlas 엔드포인트 예(2026-12-10 확인).
"""

import json

import pytest

from library import embeddings
from library.embeddings.errors import EmbeddingFailed
from library.embeddings.voyage import VoyageEmbedder

KEY = "test-key-not-a-secret"
URL = "https://embeddings.example.test/v1/embeddings"


def vector(seed):
    return [float(seed)] + [0.0] * (embeddings.DIMENSIONS - 1)


class FakeTransport:
    """응답 목록을 차례로 돌려준다. 항목이 예외면 던진다. 보낸 요청을 모두 적어 둔다."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, url, headers, body, timeout):
        self.requests.append({"url": url, "headers": headers, "body": json.loads(body), "timeout": timeout})
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def ok(count, start=0):
    data = [{"object": "embedding", "index": index, "embedding": vector(start + index)} for index in range(count)]
    return 200, json.dumps({"object": "list", "data": data, "model": "voyage-4", "usage": {"total_tokens": 7}}).encode()


def failure(status, body=b'{"detail": "boom"}', headers=None):
    return status, body


def make(transport, **overrides):
    options = {"api_key": KEY, "endpoint": URL, "model": "voyage-4", "sleep": lambda seconds: None}
    options.update(overrides)
    return VoyageEmbedder(transport=transport, **options)


def test_documents_are_sent_as_input_type_document_with_the_pinned_dimension():
    transport = FakeTransport(ok(2))

    result = make(transport).embed_documents(["첫 청크", "둘째 청크"])

    request = transport.requests[0]
    assert request["url"] == URL
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert request["body"] == {
        "input": ["첫 청크", "둘째 청크"],
        "model": "voyage-4",
        "input_type": "document",
        "output_dimension": embeddings.DIMENSIONS,
    }
    assert result == [vector(0), vector(1)]


def test_a_query_is_sent_as_input_type_query():
    transport = FakeTransport(ok(1))

    result = make(transport).embed_query("출장비 정산 기한")

    assert transport.requests[0]["body"]["input_type"] == "query"
    assert transport.requests[0]["body"]["input"] == ["출장비 정산 기한"]
    assert result == vector(0)


def test_the_response_is_put_back_in_input_order_by_index():
    shuffled = json.dumps(
        {"data": [{"index": 1, "embedding": vector(11)}, {"index": 0, "embedding": vector(10)}], "usage": {"total_tokens": 4}}
    ).encode()

    result = make(FakeTransport((200, shuffled))).embed_documents(["가", "나"])

    assert result == [vector(10), vector(11)]


def test_long_input_is_split_into_batches_and_order_is_kept():
    transport = FakeTransport(ok(2, start=0), ok(2, start=2), ok(1, start=4))

    result = make(transport, batch_max_texts=2).embed_documents(["가", "나", "다", "라", "마"])

    assert [len(request["body"]["input"]) for request in transport.requests] == [2, 2, 1]
    assert result == [vector(number) for number in range(5)]


def test_a_batch_is_also_closed_by_its_character_budget():
    transport = FakeTransport(ok(1), ok(1), ok(1))

    make(transport, batch_max_chars=9).embed_documents(["12345678", "12345678", "12"])

    assert [request["body"]["input"] for request in transport.requests] == [["12345678"], ["12345678"], ["12"]]


def test_the_heartbeat_runs_before_every_batch():
    beats = []
    transport = FakeTransport(ok(1), ok(1))

    make(transport, batch_max_texts=1).embed_documents(["가", "나"], heartbeat=lambda: beats.append(len(transport.requests)))

    assert beats == [0, 1]


def test_no_text_means_no_request():
    transport = FakeTransport()

    assert make(transport).embed_documents([]) == []
    assert transport.requests == []


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_a_transient_status_is_retried_and_then_succeeds(status):
    waits = []
    transport = FakeTransport(failure(status), ok(1))

    result = make(transport, max_retries=1, sleep=waits.append).embed_documents(["가"])

    assert result == [vector(0)]
    assert len(transport.requests) == 2
    assert len(waits) == 1


def test_a_transient_status_that_never_clears_fails_the_job_after_the_retry_budget():
    transport = FakeTransport(failure(429), failure(429), failure(429))

    with pytest.raises(EmbeddingFailed):
        make(transport, max_retries=2).embed_documents(["가"])

    assert len(transport.requests) == 3


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_a_client_error_is_not_retried(status):
    transport = FakeTransport(failure(status))

    with pytest.raises(EmbeddingFailed):
        make(transport, max_retries=3).embed_documents(["가"])

    assert len(transport.requests) == 1


@pytest.mark.parametrize("error", [TimeoutError("timed out"), ConnectionResetError("reset"), OSError("unreachable")])
def test_network_errors_are_retried_then_fail_the_job(error):
    transport = FakeTransport(error, error)

    with pytest.raises(EmbeddingFailed):
        make(transport, max_retries=1).embed_documents(["가"])

    assert len(transport.requests) == 2


def test_the_failure_maps_to_the_retryable_job_failure_code():
    with pytest.raises(EmbeddingFailed) as caught:
        make(FakeTransport(failure(401))).embed_documents(["가"])

    assert (caught.value.code, caught.value.next_action) == ("EMBEDDING_FAILED", "RETRY")


def test_a_failure_message_never_carries_the_key_or_the_text():
    body = json.dumps({"detail": f"bad key {KEY} for 비밀 본문"}).encode()

    with pytest.raises(EmbeddingFailed) as caught:
        make(FakeTransport((401, body))).embed_documents(["비밀 본문"])

    assert KEY not in str(caught.value)
    assert "비밀 본문" not in str(caught.value)


def test_a_vector_of_the_wrong_dimension_is_a_failure():
    wrong = json.dumps({"data": [{"index": 0, "embedding": [0.1, 0.2]}]}).encode()

    with pytest.raises(EmbeddingFailed):
        make(FakeTransport((200, wrong))).embed_documents(["가"])


def test_a_response_with_the_wrong_number_of_vectors_is_a_failure():
    with pytest.raises(EmbeddingFailed):
        make(FakeTransport(ok(1))).embed_documents(["가", "나"])


def test_a_body_that_is_not_json_is_a_failure():
    with pytest.raises(EmbeddingFailed):
        make(FakeTransport((200, b"<html>gateway</html>"))).embed_documents(["가"])


def test_the_model_key_is_the_model_name():
    assert make(FakeTransport()).model_key == "voyage-4"


def test_every_request_has_an_explicit_timeout():
    transport = FakeTransport(ok(1))

    make(transport, timeout=7).embed_documents(["가"])

    assert transport.requests[0]["timeout"] == 7
