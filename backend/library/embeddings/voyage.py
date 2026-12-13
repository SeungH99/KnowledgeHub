"""Voyage AI 임베딩 클라이언트(`voyage-4`, 1024차원). 표준 라이브러리 HTTP만 쓴다(voyageai 패키지 없음).

계약(Voyage 문서 Text Embeddings API, Anthropic 임베딩 안내, 2026-12-10 확인):
- `POST {endpoint}` JSON `{"input": [...], "model", "input_type": "document" | "query", "output_dimension"}`, 인증 `Authorization: Bearer <키>`.
  MongoDB Atlas 모델 API 키의 엔드포인트는 `https://ai.mongodb.com/v1/embeddings`이고(지역 범위 키는 그 지역 엔드포인트) 설정 `EMBEDDING_ENDPOINT`다.
- 요청 하나에 글 1,000개, 총 토큰 320K(voyage-4) 이하이고(https://docs.voyageai.com/reference/embeddings-api), 글 하나의 문맥 길이는 32,000 토큰이다
  (https://platform.claude.com/docs/en/build-with-claude/embeddings "Available models", 2026-12-10 확인). 한 글자를 한 토큰으로 쳐도 넘지 않게
  글 하나를 `text_max_chars`(8,000자)에서 자르고(청크 원문은 그대로 두고 임베딩 입력만 자른다) 배치는 잘린 길이로 센다
  (글 수 128개, 글자 200,000자). 거대한 블록 하나(예: 한 줄짜리 2 MiB 텍스트)가 요청 한도를 넘어 EMBEDDING_FAILED로 영영 실패하는 것을 막는다.
- 응답 `{"data": [{"index", "embedding"}], "usage": {"total_tokens"}}`. 벡터는 길이 1로 정규화돼 오므로 코사인과 내적이 같다.
- 색인은 `input_type="document"`, 질의는 `"query"`다(Voyage가 검색용 접두 문구를 붙인다).
- 429와 5xx는 일시 오류라 제한 횟수만큼 다시 보내고, 400·401·403 같은 요청 오류는 다시 보내지 않는다. 연결 오류와 http.client 예외(IncompleteRead,
  BadStatusLine)도 일시 오류다.
- 시간 상한(OPEN-12)은 요청 한 번의 전체 마감 시각이다. urllib의 timeout은 소켓 동작마다라서(응답을 한 바이트씩 흘리면 끝나지 않는다) 전송은 별도
  스레드에서 돌리고 마감 안에 못 끝나면 버린다. 기다리는 동안 wait_poll마다 heartbeat()를 불러 작업 임대를 늘리고 종료 요청을 받는다.
실패는 모두 EmbeddingFailed다. 메시지에 키, 응답 본문, 청크 글을 싣지 않는다.
"""

import http.client
import json
import threading
import time
import urllib.error
import urllib.request

from library import embeddings
from library.embeddings.errors import EmbeddingFailed

_TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
_BACKOFF_SECONDS = (1.0, 2.0, 4.0)


def urllib_transport(url, headers, body, timeout):
    """(상태 코드, 본문 바이트). HTTP 오류 응답도 값으로 돌려주고, 연결·시간 초과·깨진 응답은 OSError로 던진다.

    timeout은 전체 마감이다. 본문은 read1로 조금씩 읽으며 마감을 확인하므로 응답을 흘려 보내도 마감 뒤에는 끝난다.
    """
    deadline = time.monotonic() + timeout
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (엔드포인트는 설정 값)
                return response.status, _read_until(response, deadline)
        except urllib.error.HTTPError as error:
            return error.code, _read_until(error, deadline)
    except http.client.HTTPException as error:
        raise ConnectionError(f"깨진 HTTP 응답({type(error).__name__})") from None


def _read_until(response, deadline):
    parts = []
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError("응답이 마감 안에 끝나지 않았습니다.")
        piece = response.read1(65536)
        if not piece:
            return b"".join(parts)
        parts.append(piece)


class VoyageEmbedder:
    def __init__(
        self,
        *,
        api_key,
        endpoint,
        model,
        timeout=20,
        max_retries=1,
        batch_max_texts=128,
        batch_max_chars=200_000,
        text_max_chars=8_000,
        wait_poll=1.0,
        transport=urllib_transport,
        sleep=time.sleep,
    ):
        self.model_key = model
        self._api_key = api_key
        self._endpoint = endpoint
        self._timeout = timeout
        self._max_retries = max_retries
        self._batch_max_texts = batch_max_texts
        self._batch_max_chars = batch_max_chars
        self._text_max_chars = text_max_chars
        self._wait_poll = wait_poll
        self._transport = transport
        self._sleep = sleep

    def embed_documents(self, texts, heartbeat=None):
        """청크 글 목록의 벡터 목록(같은 순서). 배치를 보내기 전마다 heartbeat()를 부른다(작업 임대 연장)."""
        vectors = []
        for batch in self._batches(texts):
            if heartbeat is not None:
                heartbeat()
            vectors.extend(self._embed(batch, "document", heartbeat))
        return vectors

    def embed_query(self, text):
        return self._embed([text], "query")[0]

    def embed_queries(self, texts):
        """질의 여러 개를 input_type=query로 배치해 보낸다(평가 녹화용. 서비스 경로는 질의마다 `embed_query`다). 같은 순서의 벡터 목록."""
        vectors = []
        for batch in self._batches(texts):
            vectors.extend(self._embed(batch, "query"))
        return vectors

    def _batches(self, texts):
        batch, chars = [], 0
        for text in texts:
            text = text[: self._text_max_chars]
            if batch and (len(batch) >= self._batch_max_texts or chars + len(text) > self._batch_max_chars):
                yield batch
                batch, chars = [], 0
            batch.append(text)
            chars += len(text)
        if batch:
            yield batch

    def _embed(self, texts, input_type, heartbeat=None):
        texts = [text[: self._text_max_chars] for text in texts]
        body = json.dumps(
            {"input": texts, "model": self.model_key, "input_type": input_type, "output_dimension": embeddings.DIMENSIONS}
        ).encode("utf-8")
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"}
        status, payload = self._send_with_retries(headers, body, heartbeat)
        return self._vectors(status, payload, len(texts))

    def _call_within_deadline(self, headers, body, heartbeat):
        """전송을 스레드에서 돌리고 전체 마감(timeout초)까지만 기다린다. 기다리는 동안 heartbeat()를 부른다. 마감을 넘기면 TimeoutError다(스레드는 버린다)."""
        outcome = {}

        def run():
            try:
                outcome["value"] = self._transport(self._endpoint, headers, body, self._timeout)
            except BaseException as error:  # noqa: BLE001 (호출한 쪽 스레드로 넘긴다)
                outcome["error"] = error

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        deadline = time.monotonic() + self._timeout
        while thread.is_alive():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("임베딩 요청이 마감 안에 끝나지 않았습니다.")
            thread.join(min(self._wait_poll, remaining))
            if thread.is_alive() and heartbeat is not None:
                heartbeat()
        if "error" in outcome:
            raise outcome["error"]
        return outcome["value"]

    def _send_with_retries(self, headers, body, heartbeat=None):
        for attempt in range(self._max_retries + 1):
            last = attempt == self._max_retries
            try:
                status, payload = self._call_within_deadline(headers, body, heartbeat)
            except (OSError, http.client.HTTPException) as error:
                if last:
                    raise EmbeddingFailed(f"임베딩 요청이 연결되지 않았습니다({type(error).__name__}).") from None
            else:
                if status not in _TRANSIENT_STATUSES or last:
                    return status, payload
            self._sleep(_BACKOFF_SECONDS[min(attempt, len(_BACKOFF_SECONDS) - 1)])
        raise AssertionError("unreachable")  # pragma: no cover

    def _provider_detail(self, payload):
        """오류 본문에서 사람이 읽을 설명을 200자 안으로 돌려준다. 키 값은 `[key]`로 가리고 헤더는 읽지 않는다.

        공급자(MongoDB Atlas 엔드포인트)의 오류 본문 모양을 확인하지 못해, 알려진 모양을 차례로 찾고 없으면 본문 전체를 쓴다:
        `detail`(글자), `message`(글자), `error`(글자 또는 그 안의 `message`), 그다음 본문 전체(JSON이 아니어도).
        본문이 비어 있으면 None.
        """
        text = payload.decode("utf-8", errors="replace") if isinstance(payload, (bytes, bytearray)) else str(payload)
        found = self._explanation_in(text)
        if found is None:
            found = text
        if self._api_key:
            found = found.replace(self._api_key, "[key]")
        found = " ".join(found.split())[:200]
        return found or None

    @staticmethod
    def _explanation_in(text):
        try:
            body = json.loads(text)
        except ValueError:
            return None
        if not isinstance(body, dict):
            return None
        candidates = [body.get("detail"), body.get("message")]
        error = body.get("error")
        candidates.append(error.get("message") if isinstance(error, dict) else error)
        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                return candidate
        return None

    def _vectors(self, status, payload, expected):
        if status != 200:
            error = EmbeddingFailed(f"임베딩 공급자가 HTTP {status}로 거절했습니다.")
            error.status_code = status
            error.provider_detail = self._provider_detail(payload)
            raise error
        try:
            rows = sorted(json.loads(payload)["data"], key=lambda row: row["index"])
            vectors = [[float(value) for value in row["embedding"]] for row in rows]
        except (ValueError, KeyError, TypeError):
            raise EmbeddingFailed("임베딩 응답을 읽을 수 없습니다.") from None
        if len(vectors) != expected or any(len(vector) != embeddings.DIMENSIONS for vector in vectors):
            raise EmbeddingFailed("임베딩 응답의 벡터 수나 차원이 요청과 다릅니다.")
        return vectors
