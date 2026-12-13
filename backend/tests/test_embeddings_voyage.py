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
    options = {"api_key": KEY, "endpoint": URL, "model": "voyage-4", "sleep": lambda seconds: None, "wait_poll": 0.02}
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


# --- 리뷰 지적 1: 글 하나·요청 하나의 상한 ---
# 근거(2026-12-10 확인): voyage-4 글 하나의 문맥 길이 32,000 토큰(Anthropic 임베딩 안내 "Available models" 표),
# 요청 하나는 글 1,000개 이하·총 320K 토큰 이하(Voyage 문서 Text Embeddings API, https://docs.voyageai.com/reference/embeddings-api).
# 한 글자를 한 토큰으로 쳐도 넘지 않게 글 하나 8,000자, 요청 하나 200,000자로 막는다.


def test_a_text_over_the_cap_is_cut_before_it_is_sent_but_the_batch_count_follows_the_cut_length():
    transport = FakeTransport(ok(2), ok(1))

    make(transport, text_max_chars=10, batch_max_chars=20).embed_documents(["가" * 25, "나" * 25, "다" * 3])

    sent = [request["body"]["input"] for request in transport.requests]
    assert sent == [["가" * 10, "나" * 10], ["다" * 3]]


def test_a_query_over_the_cap_is_cut_too():
    transport = FakeTransport(ok(1))

    make(transport, text_max_chars=10).embed_query("질" * 50)

    assert transport.requests[0]["body"]["input"] == ["질" * 10]


def test_no_request_ever_exceeds_the_text_count_the_per_text_cap_or_the_character_budget():
    import random

    rng = random.Random(3)
    texts = [("가" * rng.choice([1, 5, 40, 300, 5000])) for _ in range(200)]

    class Recording(FakeTransport):
        def __call__(self, url, headers, body, timeout):
            inputs = json.loads(body)["input"]
            self.requests.append({"body": {"input": inputs}})
            return ok(len(inputs))

    transport = Recording()
    make(transport, batch_max_texts=16, batch_max_chars=1000, text_max_chars=200).embed_documents(texts)

    assert sum(len(request["body"]["input"]) for request in transport.requests) == 200
    for request in transport.requests:
        inputs = request["body"]["input"]
        assert len(inputs) <= 16
        assert all(len(text) <= 200 for text in inputs)
        assert sum(len(text) for text in inputs) <= 1000 or len(inputs) == 1


def test_the_default_caps_stay_below_the_provider_limits():
    from django.conf import settings

    # voyage-4: 글 하나 32,000 토큰, 요청 하나 320K 토큰·1,000개. 한 글자를 한 토큰으로 봐도 넘지 않아야 한다.
    assert settings.EMBEDDING_TEXT_MAX_CHARS <= 32_000
    assert settings.EMBEDDING_BATCH_MAX_CHARS <= 320_000
    assert settings.EMBEDDING_BATCH_MAX_TEXTS <= 1000
    assert settings.EMBEDDING_TEXT_MAX_CHARS <= settings.EMBEDDING_BATCH_MAX_CHARS


# --- 리뷰 지적 2: 요청 하나의 전체 마감 시각과 기다리는 동안의 박동 ---


def test_a_response_that_never_finishes_fails_within_the_deadline_not_after_it():
    import time

    def dripping(url, headers, body, timeout):
        time.sleep(5)
        return ok(1)

    started = time.monotonic()
    with pytest.raises(EmbeddingFailed):
        make(dripping, timeout=0.3, max_retries=0, wait_poll=0.02).embed_documents(["가"])

    assert time.monotonic() - started < 2


def test_the_retry_budget_is_spent_in_whole_deadlines_not_per_socket_operation():
    import time

    calls = []

    def dripping(url, headers, body, timeout):
        calls.append(1)
        time.sleep(5)

    started = time.monotonic()
    with pytest.raises(EmbeddingFailed):
        make(dripping, timeout=0.2, max_retries=2, wait_poll=0.02).embed_documents(["가"])

    assert len(calls) == 3
    assert time.monotonic() - started < 3


def test_the_heartbeat_keeps_running_while_waiting_for_a_slow_response():
    import time

    def slow(url, headers, body, timeout):
        time.sleep(0.4)
        return ok(1)

    beats = []

    result = make(slow, timeout=5, wait_poll=0.05).embed_documents(["가"], heartbeat=lambda: beats.append(1))

    assert result == [vector(0)]
    assert len(beats) >= 5


def test_a_heartbeat_that_raises_stops_the_wait_at_once():
    import time

    class Stop(Exception):
        pass

    def slow(url, headers, body, timeout):
        time.sleep(5)

    def heartbeat():
        if time.monotonic() - started > 0.2:
            raise Stop

    started = time.monotonic()
    with pytest.raises(Stop):
        make(slow, timeout=20, wait_poll=0.05).embed_documents(["가"], heartbeat=heartbeat)

    assert time.monotonic() - started < 2


# --- 리뷰 지적 3: http.client 예외도 연결 오류다 ---


@pytest.mark.parametrize("error", [__import__("http.client").client.IncompleteRead(b"ab"), __import__("http.client").client.BadStatusLine("x")])
def test_http_client_errors_are_connection_errors_retried_then_failed(error):
    transport = FakeTransport(error, error)

    with pytest.raises(EmbeddingFailed):
        make(transport, max_retries=1).embed_documents(["가"])

    assert len(transport.requests) == 2


class LocalServer:
    """시험 안에서만 쓰는 127.0.0.1 소켓 서버. 응답 줄을 한 바이트씩 흘리거나 깨진 상태 줄을 준다(외부 네트워크 아님)."""

    def __init__(self, mode):
        import socket
        import threading

        self.mode = mode
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}/v1/embeddings"
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        import time

        try:
            conn, _ = self.sock.accept()
            conn.recv(65536)
            if self.mode == "garbage":
                conn.sendall(b"NOT-HTTP garbage\r\n\r\n")
            else:
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
                for _ in range(1000):
                    conn.sendall(b"x")
                    time.sleep(0.1)
            conn.close()
        except OSError:
            pass

    def close(self):
        self.sock.close()


def test_the_real_transport_gives_up_on_a_body_that_drips_past_its_deadline():
    import time

    from library.embeddings.voyage import urllib_transport

    server = LocalServer("drip")
    started = time.monotonic()
    try:
        with pytest.raises(OSError):
            urllib_transport(server.url, {}, b"{}", 0.5)
    finally:
        server.close()

    assert time.monotonic() - started < 2


def test_the_real_transport_turns_a_malformed_response_into_a_connection_error():
    from library.embeddings.voyage import urllib_transport

    server = LocalServer("garbage")
    try:
        with pytest.raises(OSError):
            urllib_transport(server.url, {}, b"{}", 2)
    finally:
        server.close()


def test_many_queries_are_sent_together_as_input_type_query_in_batches():
    transport = FakeTransport(ok(2), ok(1, start=2))

    result = make(transport, batch_max_texts=2).embed_queries(["질문 하나", "질문 둘", "질문 셋"])

    assert [request["body"]["input_type"] for request in transport.requests] == ["query", "query"]
    assert [request["body"]["input"] for request in transport.requests] == [["질문 하나", "질문 둘"], ["질문 셋"]]
    assert result == [vector(0), vector(1), vector(2)]


# 녹화 속도 조절(이슈 18): 429를 가려내고 공급자가 말한 이유를 오류 속성으로 남긴다. 운영 문구는 그대로다.

def rejected(status, detail):
    return status, json.dumps({"detail": detail}).encode()


def test_a_429_keeps_the_operational_message_and_carries_the_status_and_the_provider_explanation_as_attributes():
    transport = FakeTransport(rejected(429, "Rate limit exceeded: 3 RPM and 10K TPM for this account."))

    with pytest.raises(EmbeddingFailed) as caught:
        make(transport, max_retries=0).embed_documents(["가"])

    assert str(caught.value) == "임베딩 공급자가 HTTP 429로 거절했습니다."  # 운영 문구(작업 실패 문구와 프런트 매핑의 기준)는 바뀌지 않는다
    assert caught.value.status_code == 429
    assert caught.value.provider_detail == "Rate limit exceeded: 3 RPM and 10K TPM for this account."


def test_the_provider_explanation_is_cut_to_200_characters_and_never_contains_the_key_or_headers():
    long_text = f"한도 초과 {KEY} " + "가" * 400
    transport = FakeTransport(rejected(429, long_text))

    with pytest.raises(EmbeddingFailed) as caught:
        make(transport, max_retries=0).embed_documents(["가"])

    detail = caught.value.provider_detail
    assert len(detail) <= 200 and KEY not in detail and "Authorization" not in detail


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (json.dumps({"error": {"message": "Too many tokens per minute"}}).encode(), "Too many tokens per minute"),
        (json.dumps({"message": "Slow down"}).encode(), "Slow down"),
        (json.dumps({"error": "rate_limited"}).encode(), "rate_limited"),
        (json.dumps({"detail": "first", "message": "second", "error": "third"}).encode(), "first"),  # 순서: detail, message, error
        (json.dumps({"message": "second", "error": {"message": "third"}}).encode(), "second"),
        (json.dumps({"detail": ["a"], "error": {"message": "from error"}}).encode(), "from error"),  # detail이 글자가 아니면 다음 키
        ("Too  Many\nRequests (분당 상한)".encode(), "Too Many Requests (분당 상한)"),  # JSON이 아니면 본문 전체를 공백 정리
        (b"<html>429</html>", "<html>429</html>"),
        (b'{"error": 3}', '{"error": 3}'),  # 쓸 글자가 하나도 없으면 본문 전체
        (b'{"detail": ["a", "b"]}', '{"detail": ["a", "b"]}'),
    ],
)
def test_the_provider_explanation_is_found_in_the_usual_error_shapes_or_else_the_whole_body(body, expected):
    transport = FakeTransport((429, body))

    with pytest.raises(EmbeddingFailed) as caught:
        make(transport, max_retries=0).embed_documents(["가"])

    assert caught.value.status_code == 429 and caught.value.provider_detail == expected


def test_an_empty_body_has_no_provider_detail():
    transport = FakeTransport((429, b"  \n"))

    with pytest.raises(EmbeddingFailed) as caught:
        make(transport, max_retries=0).embed_documents(["가"])

    assert caught.value.provider_detail is None


@pytest.mark.parametrize(
    "body",
    [
        json.dumps({"message": f"bad key {KEY} given"}).encode(),
        json.dumps({"error": {"message": f"bad key {KEY}"}}).encode(),
        f"plain text with {KEY} inside".encode(),
        json.dumps({"detail": ["x"], "echo": KEY}).encode(),
        ("x" * 190 + KEY).encode(),  # 키가 200자 경계에 걸쳐도 일부가 새지 않는다
    ],
)
def test_the_key_is_hidden_in_every_shape_and_the_text_is_cut_to_200_characters(body):
    transport = FakeTransport((429, body + b" " + "가".encode() * 300))

    with pytest.raises(EmbeddingFailed) as caught:
        make(transport, max_retries=0).embed_documents(["가"])

    detail = caught.value.provider_detail
    assert KEY not in detail and len(detail) <= 200


def test_other_failures_have_no_status_code_attribute_value_other_than_their_own():
    transport = FakeTransport((400, b'{"detail": "bad input"}'))

    with pytest.raises(EmbeddingFailed) as caught:
        make(transport, max_retries=0).embed_documents(["가"])

    assert caught.value.status_code == 400 and caught.value.provider_detail == "bad input"
