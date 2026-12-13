"""녹화 계획(이슈 18): 평가가 임베딩 공급자에게 물을 모든 입력. 사용자가 진짜 키로 한 번 녹화하면 모든 비교 설정을 이 파일 하나로 돌릴 수 있어야 한다.

- 문서 입력: 비교할 청크 크기마다 시드 코퍼스를 실제 파서와 청킹으로 묶은 청크 글(같은 글은 한 번만).
- 질의 입력: 평가셋 30건, 탐침 10건, 후속 질문 20건의 두 가지 질의 구성(현재 질문 + 직전 질문 1개, 현재 질문만).
코퍼스·파서 출력·청크 규격·질의가 바뀌면 이 계획의 `digest()`와 입력이 바뀌고, 녹화 파일에 없는 입력은 재생 때 `RecordedVectorMissing`(re-record)이 된다.
공급자 토큰 수는 호출 전에는 알 수 없어 글자 수에서 범위로 어림한다(한국어 한 글자가 0.5~1 토큰이라는 가정, 측정값이 아님).
"""

import hashlib
import math
from dataclasses import dataclass

from django.conf import settings

from evaluation import corpus
from library.embeddings import recorded
from library.formats import chunking

DEFAULT_SIZES = (400, 800, 1200)
TOKENS_PER_CHAR_LOW = 0.5
TOKENS_PER_CHAR_HIGH = 1.0


@dataclass(frozen=True)
class Plan:
    sizes: tuple
    documents: list
    queries: list
    per_size: dict

    def inputs(self):
        return [("document", text) for text in self.documents] + [("query", text) for text in self.queries]

    def digest(self):
        payload = "\n".join(f"{kind}:{recorded.digest(text)}" for kind, text in self.inputs())
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def estimate(self, batch_max_texts=None, batch_max_chars=None):
        """텍스트 수, 글자 수, 토큰 범위, 요청 수(배치)."""
        batch_max_texts = batch_max_texts or settings.EMBEDDING_BATCH_MAX_TEXTS
        batch_max_chars = batch_max_chars or settings.EMBEDDING_BATCH_MAX_CHARS
        sent = {"document": [recorded.embedding_input(t) for t in self.documents], "query": [recorded.embedding_input(t) for t in self.queries]}
        characters = sum(len(t) for texts in sent.values() for t in texts)
        requests = sum(_batches(texts, batch_max_texts, batch_max_chars) for texts in sent.values())
        return {
            "document_texts": len(self.documents),
            "query_texts": len(self.queries),
            "characters": characters,
            "tokens_low": math.ceil(characters * TOKENS_PER_CHAR_LOW),
            "tokens_high": math.ceil(characters * TOKENS_PER_CHAR_HIGH),
            "requests": requests,
        }


def _batches(texts, max_texts, max_chars):
    count, size, chars = 0, 0, 0
    for text in texts:
        if size and (size >= max_texts or chars + len(text) > max_chars):
            count, size, chars = count + 1, 0, 0
        size += 1
        chars += len(text)
    return count + (1 if size else 0)


def chunk_texts(size):
    """시드 코퍼스를 청크 크기 size로 묶은 청크 글의 목록(색인이 임베딩하는 글과 같다)."""
    texts = []
    for document in corpus.documents():
        blocks = corpus.parse(document)
        texts += [chunk.text for chunk in chunking.chunk_blocks(document.format, blocks, size)]
    return texts


def queries_of(data):
    queries = [case.question for case in data.cases] + [probe.question for probe in data.probes]
    for follow in data.followups:
        queries += [follow.question, f"{follow.question} {follow.history[-1].question}"]
    return queries


def build(data, sizes=DEFAULT_SIZES):
    documents, per_size = [], {}
    for size in sizes:
        texts = chunk_texts(size)
        per_size[size] = len(set(texts))
        documents += texts
    return Plan(tuple(sizes), list(dict.fromkeys(documents)), list(dict.fromkeys(queries_of(data))), per_size)
