"""녹화 벡터 임베딩(`KH_EMBEDDING_BACKEND=recorded`, 이슈 18). 진짜 공급자(Voyage)에서 한 번 받아 저장소에 둔 벡터를 재생한다. 네트워크를 쓰지 않는다.

키는 (input_type, 입력 글 sha256)이고 모델은 파일 머리글이 정한다. 입력 글은 공급자에 실제로 보내는 글이라 `EMBEDDING_TEXT_MAX_CHARS`에서 자른 뒤의 글이다
(`voyage.py`와 같은 규칙). 없는 키는 가짜 벡터로 대신하지 않고 `RecordedVectorMissing`으로 크게 실패한다: 코퍼스·파서 출력·청크 규격·질의가 바뀌었는데 다시 녹화하지
않았다는 뜻이고, 조용히 대신하면 검색 관문이 거짓이 된다.

파일 형식(gzip, UTF-8 JSON 줄): 첫 줄은 머리글 `{"kh_recorded_embeddings": 1, "model", "dimensions", "dtype": "f32"|"f16", "count", "recorded_at"}`이고
다음 줄마다 `{"t": "document"|"query", "h": sha256 16진수, "v": 리틀엔디언 부동소수 배열의 base64}`다. (t, h) 순으로 정렬하고 gzip 시각을 0으로 두어 같은 입력은 같은 바이트를 낸다.
"""

import base64
import gzip
import hashlib
import json
import struct

from django.conf import settings

from library import embeddings

FORMAT_VERSION = 1
INPUT_TYPES = ("document", "query")
DTYPES = {"f32": "f", "f16": "e"}
BYTES_PER_VALUE = {"f32": 4, "f16": 2}


class RecordedFileError(Exception):
    """녹화 파일이 없거나 형식이 맞지 않는다."""


class RecordedVectorMissing(Exception):
    """녹화하지 않은 입력이다. 다시 녹화해야 한다(가짜 벡터로 대신하지 않는다)."""


def embedding_input(text):
    """공급자에 실제로 보내는 글(길이 상한에서 자른 뒤)."""
    return text[: settings.EMBEDDING_TEXT_MAX_CHARS]


def digest(text):
    return hashlib.sha256(embedding_input(text).encode("utf-8")).hexdigest()


def key_of(input_type, text):
    return (input_type, digest(text))


def _pack(vector, dtype):
    return base64.b64encode(struct.pack(f"<{len(vector)}{DTYPES[dtype]}", *vector)).decode("ascii")


def _unpack(encoded, dtype, dimensions):
    raw = base64.b64decode(encoded)
    if len(raw) != dimensions * BYTES_PER_VALUE[dtype]:
        raise RecordedFileError("벡터 길이가 머리글의 차원과 다릅니다.")
    return list(struct.unpack(f"<{dimensions}{DTYPES[dtype]}", raw))


def write_file(path, *, model, entries, recorded_at, dtype="f32", extra=None):
    """entries는 (input_type, 글, 벡터)의 반복 가능한 값. 같은 키는 하나만 남기고 (t, h) 순으로 쓴다. 쓴 항목 수를 돌려주는 대신 경로를 돌려준다."""
    if dtype not in DTYPES:
        raise RecordedFileError(f"알 수 없는 dtype입니다: {dtype!r}")
    rows = {}
    for input_type, text, vector in entries:
        if input_type not in INPUT_TYPES:
            raise RecordedFileError(f"알 수 없는 input_type입니다: {input_type!r}")
        if len(vector) != embeddings.DIMENSIONS:
            raise RecordedFileError(f"벡터 차원이 {embeddings.DIMENSIONS}이 아닙니다: {len(vector)}")
        rows[key_of(input_type, text)] = vector
    header = {
        "kh_recorded_embeddings": FORMAT_VERSION,
        "model": model,
        "dimensions": embeddings.DIMENSIONS,
        "dtype": dtype,
        "count": len(rows),
        "recorded_at": recorded_at,
        **(extra or {}),  # 부분 파일이 계획 sha256을 적는 자리(완성 파일은 비운다). 읽는 쪽은 모르는 키를 무시한다
    }
    lines = [json.dumps(header, ensure_ascii=False)]
    for (input_type, sha), vector in sorted(rows.items()):
        lines.append(json.dumps({"t": input_type, "h": sha, "v": _pack(vector, dtype)}))
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as handle:
        handle.write(payload)
    return path


class RecordedEmbedder:
    """파일에 있는 벡터만 돌려주는 임베더. `embed_documents`·`embed_query`는 `FakeEmbedder`·`VoyageEmbedder`와 같은 모양이다."""

    def __init__(self, model, vectors, recorded_at=None, header=None):
        self.model_key = model
        self.recorded_at = recorded_at
        self.header = header or {}
        self._vectors = vectors

    @property
    def count(self):
        return len(self._vectors)

    @classmethod
    def load(cls, path):
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                header = json.loads(handle.readline())
                body = [json.loads(line) for line in handle if line.strip()]
        except FileNotFoundError:
            raise RecordedFileError(f"녹화 파일이 없습니다: {path}") from None
        except (OSError, ValueError) as error:
            raise RecordedFileError(f"녹화 파일을 읽을 수 없습니다({type(error).__name__}).") from None
        if header.get("kh_recorded_embeddings") != FORMAT_VERSION:
            raise RecordedFileError("녹화 파일의 형식 버전이 맞지 않습니다.")
        dtype, dimensions = header.get("dtype"), header.get("dimensions")
        if dtype not in DTYPES or dimensions != embeddings.DIMENSIONS or not header.get("model"):
            raise RecordedFileError("녹화 파일의 머리글(model, dtype, dimensions)이 맞지 않습니다.")
        if header.get("count") != len(body):
            raise RecordedFileError(f"녹화 파일이 잘렸습니다: 머리글 count {header.get('count')}, 실제 {len(body)}.")
        vectors = {(row["t"], row["h"]): _unpack(row["v"], dtype, dimensions) for row in body}
        return cls(header["model"], vectors, header.get("recorded_at"), header)

    def missing(self, inputs):
        """inputs는 (input_type, 글)의 반복 가능한 값. 녹화에 없는 것만 순서대로 돌려준다."""
        return [(input_type, text) for input_type, text in inputs if key_of(input_type, text) not in self._vectors]

    def _lookup(self, input_type, text):
        try:
            return list(self._vectors[key_of(input_type, text)])
        except KeyError:
            raise RecordedVectorMissing(
                f"녹화하지 않은 {input_type} 입력입니다(sha256 {digest(text)[:12]}, {len(text)}자). "
                "코퍼스, 파서 출력, 청크 규격, 질의 중 하나가 바뀌었습니다: re-record needed "
                "(python manage.py record_embeddings)."
            ) from None

    def embed_documents(self, texts, heartbeat=None):
        if heartbeat is not None:
            heartbeat()
        return [self._lookup("document", text) for text in texts]

    def embed_query(self, text):
        return self._lookup("query", text)
