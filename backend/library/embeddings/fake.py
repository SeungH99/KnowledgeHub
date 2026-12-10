"""결정적 가짜 임베딩(시험, CI, 로컬 기본). 네트워크를 쓰지 않는다.

낱말 해시 특징(feature hashing)이다: 공백으로 나눈 낱말마다 열 하나와 부호를 해시로 정해 더하고 길이 1로 맞춘다. 같은 글은 늘 같은 벡터이고,
낱말을 공유하는 글은 더 가깝다(검색 시험이 쓸 만한 성질이다). 진짜 모델과 섞이지 않도록 model_key가 다르다.
"""

import hashlib
import math

from library import embeddings

MODEL_KEY = "fake-hash-1024"


def _token_slot(token):
    digest = hashlib.sha256(token.encode("utf-8")).digest()
    column = int.from_bytes(digest[:4], "big") % embeddings.DIMENSIONS
    sign = 1.0 if digest[4] % 2 == 0 else -1.0
    return column, sign


class FakeEmbedder:
    model_key = MODEL_KEY

    def _embed(self, text):
        vector = [0.0] * embeddings.DIMENSIONS
        for token in text.split():
            column, sign = _token_slot(token)
            vector[column] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            # 낱말이 없으면(빈 글) 해시한 글 전체로 한 칸을 정한다. 길이 1을 지키려는 것이다.
            column, sign = _token_slot(text)
            vector[column], norm = sign, 1.0
        return [value / norm for value in vector]

    def embed_documents(self, texts, heartbeat=None):
        if heartbeat is not None:
            heartbeat()
        return [self._embed(text) for text in texts]

    def embed_query(self, text):
        return self._embed(text)
