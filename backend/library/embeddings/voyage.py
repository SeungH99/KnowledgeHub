"""Voyage AI 임베딩 클라이언트(`voyage-4`, 1024차원). 표준 라이브러리 HTTP만 쓴다(voyageai 패키지 없음).

계약(Voyage 문서 Text Embeddings API, Anthropic 임베딩 안내, 2026-12-10 확인):
- `POST {endpoint}` JSON `{"input": [...], "model", "input_type": "document" | "query", "output_dimension"}`, 인증 `Authorization: Bearer <키>`.
  MongoDB Atlas 모델 API 키의 엔드포인트는 `https://ai.mongodb.com/v1/embeddings`이고(지역 범위 키는 그 지역 엔드포인트) 설정 `EMBEDDING_ENDPOINT`다.
- 요청 하나에 글 1,000개, 총 토큰 320K(voyage-4) 이하다. 청크는 800자 안팎이라 글자 수로 배치를 먼저 닫는다(배치 글자 수 상한).
- 응답 `{"data": [{"index", "embedding"}], "usage": {"total_tokens"}}`. 벡터는 길이 1로 정규화돼 오므로 코사인과 내적이 같다.
- 색인은 `input_type="document"`, 질의는 `"query"`다(Voyage가 검색용 접두 문구를 붙인다).
- 429와 5xx는 일시 오류라 제한 횟수만큼 다시 보내고, 400·401·403 같은 요청 오류는 다시 보내지 않는다. 시간 상한은 요청마다 명시한다(OPEN-12).
실패는 모두 EmbeddingFailed다. 메시지에 키, 응답 본문, 청크 글을 싣지 않는다.
"""

import json
import time
import urllib.error
import urllib.request

from library import embeddings
from library.embeddings.errors import EmbeddingFailed

_TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
_BACKOFF_SECONDS = (1.0, 2.0, 4.0)


def urllib_transport(url, headers, body, timeout):
    """(상태 코드, 본문 바이트). HTTP 오류 응답도 값으로 돌려주고, 연결·시간 초과는 OSError로 던진다."""
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (엔드포인트는 설정 값)
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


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
        self._transport = transport
        self._sleep = sleep

    def embed_documents(self, texts, heartbeat=None):
        """청크 글 목록의 벡터 목록(같은 순서). 배치를 보내기 전마다 heartbeat()를 부른다(작업 임대 연장)."""
        vectors = []
        for batch in self._batches(texts):
            if heartbeat is not None:
                heartbeat()
            vectors.extend(self._embed(batch, "document"))
        return vectors

    def embed_query(self, text):
        return self._embed([text], "query")[0]

    def _batches(self, texts):
        batch, chars = [], 0
        for text in texts:
            if batch and (len(batch) >= self._batch_max_texts or chars + len(text) > self._batch_max_chars):
                yield batch
                batch, chars = [], 0
            batch.append(text)
            chars += len(text)
        if batch:
            yield batch

    def _embed(self, texts, input_type):
        body = json.dumps(
            {"input": texts, "model": self.model_key, "input_type": input_type, "output_dimension": embeddings.DIMENSIONS}
        ).encode("utf-8")
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}"}
        status, payload = self._send_with_retries(headers, body)
        return self._vectors(status, payload, len(texts))

    def _send_with_retries(self, headers, body):
        for attempt in range(self._max_retries + 1):
            last = attempt == self._max_retries
            try:
                status, payload = self._transport(self._endpoint, headers, body, self._timeout)
            except OSError as error:
                if last:
                    raise EmbeddingFailed(f"임베딩 요청이 연결되지 않았습니다({type(error).__name__}).") from None
            else:
                if status not in _TRANSIENT_STATUSES or last:
                    return status, payload
            self._sleep(_BACKOFF_SECONDS[min(attempt, len(_BACKOFF_SECONDS) - 1)])
        raise AssertionError("unreachable")  # pragma: no cover

    def _vectors(self, status, payload, expected):
        if status != 200:
            raise EmbeddingFailed(f"임베딩 공급자가 HTTP {status}로 거절했습니다.")
        try:
            rows = sorted(json.loads(payload)["data"], key=lambda row: row["index"])
            vectors = [[float(value) for value in row["embedding"]] for row in rows]
        except (ValueError, KeyError, TypeError):
            raise EmbeddingFailed("임베딩 응답을 읽을 수 없습니다.") from None
        if len(vectors) != expected or any(len(vector) != embeddings.DIMENSIONS for vector in vectors):
            raise EmbeddingFailed("임베딩 응답의 벡터 수나 차원이 요청과 다릅니다.")
        return vectors
