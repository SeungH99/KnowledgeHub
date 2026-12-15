"""하이브리드 후보(시스템 아키텍처 3.3, ERD 5절): pg_bigm 키워드 + pgvector 정확 검색을 ACL 집합 위에서 따로 순위 매기고 RRF로 합친다.

두 갈래 모두 ACL 조인(`acl.active_chunks_from`)을 순위 계산 전에 적용한다. 낱말은 한글의 조사·어미를 뗀 어간이고 질문 낱말은 뺀다(`search/words.py`, 이슈 43).
키워드는 낱말마다 `LIKE '%낱말%'`(pg_bigm GIN 색인이 2음절도 받는다)로 후보를
고르고 질의 낱말을 많이 가진 순, 같으면 `bigm_similarity` 순으로 매긴다. 벡터는 현재 임베딩 모델의 벡터만 정확 검색(색인 없음, OPEN-04)으로 코사인 거리 순이다.
후보 수·RRF 상수는 설정값이고 이슈 18에서 확정한다(OPEN-18). 질의 임베딩 실패와 DB 시간 초과는 503 SEARCH_UNAVAILABLE이다(OPEN-12).
"""

import logging
from dataclasses import dataclass

from django.conf import settings
from django.db import OperationalError, connection, transaction

from config.api_exceptions import ProblemError
from library.embeddings.backend import get_embedder
from library.embeddings.errors import EmbeddingFailed
from search import acl
from search import words as keyword_words

logger = logging.getLogger("knowledgehub.search")

@dataclass(frozen=True)
class Candidate:
    chunk_id: object
    score: float
    keyword_rank: int | None
    vector_rank: int | None
    similarity: float | None  # 벡터 코사인 유사도(벡터 갈래에 든 후보만)


@dataclass(frozen=True)
class SearchResult:
    candidates: list
    # 키워드 갈래가 찾은 청크 수(상한 SEARCH_KEYWORD_LIMIT). 평가 보고(retrieval.py, keyword_diagnosis.py)가 잡음 정도를 보려고 기록할 뿐이다.
    # 근거 충분성 판정은 쓰지 않는다(이슈 42). 낱말 정규화 뒤에는 어간이 넓게 걸려 이 수가 상한에 닿는 질의가 늘 수 있고 그것만으로 순위가 나빠졌다는 뜻은 아니다(이슈 43).
    keyword_hits: int
    top_similarity: float | None  # 벡터 갈래 최상위 유사도


def keywords(query):
    """질의에서 LIKE로 걸 낱말: 조사·어미를 뗀 어간에서 불용어와 중복을 빼고 앞에서 `SEARCH_MAX_KEYWORDS`개(search/words.py). 상한은 정규화 뒤에 건다."""
    return keyword_words.extract(query)[: settings.SEARCH_MAX_KEYWORDS]


def rrf_merge(keyword_ids, vector_ids, k, similarities=None):
    """두 순위 목록(ID 목록, 앞이 1위)을 RRF 점수 합 1/(k+순위)로 합친다. 점수가 같으면 청크 ID 순이다."""
    similarities = similarities or {}
    keyword_rank = {chunk_id: rank for rank, chunk_id in enumerate(keyword_ids, start=1)}
    vector_rank = {chunk_id: rank for rank, chunk_id in enumerate(vector_ids, start=1)}
    merged = []
    for chunk_id in {*keyword_rank, *vector_rank}:
        score = sum(1 / (k + rank[chunk_id]) for rank in (keyword_rank, vector_rank) if chunk_id in rank)
        merged.append(Candidate(chunk_id, score, keyword_rank.get(chunk_id), vector_rank.get(chunk_id), similarities.get(chunk_id)))
    return sorted(merged, key=lambda item: (-item.score, str(item.chunk_id)))


def keyword_query(scope, query, words):
    """키워드 갈래의 (SQL, 매개변수). 측정 도구(measure_search)도 이 조립기로 계획을 본다."""
    if not words:
        raise ValueError("keyword_query needs at least one word; skip the keyword leg when there are none")
    source, params = acl.active_chunks_from(scope)
    conditions = " OR ".join("lower(c.text) LIKE lower(%s)" for _ in words)
    matched = " + ".join("(lower(c.text) LIKE lower(%s))::int" for _ in words)
    patterns = [f"%{word}%" for word in words]
    # 순위: 청크가 가진 질의 낱말 수가 많은 순, 같으면 2-gram 유사도, 같으면 ID. 유사도만 쓰면 짧은 청크가 늘 이긴다.
    sql = f"""
        SELECT c.id {source}
        WHERE {conditions}
        ORDER BY ({matched}) DESC, bigm_similarity(lower(c.text), lower(%s)) DESC, c.id
        LIMIT %s
    """
    return sql, [*params, *patterns, *patterns, query, settings.SEARCH_KEYWORD_LIMIT]


def word_chunk_counts(scope, words):
    """낱말마다 그 낱말이 걸리는 청크 수. 키워드 갈래와 같은 ACL 조각(`acl.active_chunks_from`) 위에서 세므로 읽을 수 없는 청크는 세지 않는다."""
    if not words:
        return {}
    source, params = acl.active_chunks_from(scope)
    patterns = [f"%{word}%" for word in words]
    counts = ", ".join("count(*) FILTER (WHERE lower(c.text) LIKE lower(%s))" for _ in words)
    conditions = " OR ".join("lower(c.text) LIKE lower(%s)" for _ in words)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {counts} {source} WHERE {conditions}", [*patterns, *params, *patterns])
        return dict(zip(words, cursor.fetchone()))


def _keyword_rows(scope, query, words):
    sql, params = keyword_query(scope, query, words)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return [row[0] for row in cursor.fetchall()]


def vector_query(scope, vector, model_key):
    """벡터 갈래의 (SQL, 매개변수)."""
    source, params = acl.active_chunks_from(scope)
    literal = "[" + ",".join(repr(float(value)) for value in vector) + "]"
    sql = f"""
        SELECT c.id, 1 - (e.embedding <=> %s::vector) AS similarity
        {source}
        JOIN library_chunkembedding e ON e.chunk_id = c.id AND e.model_key = %s
        ORDER BY e.embedding <=> %s::vector, c.id
        LIMIT %s
    """
    return sql, [literal, *params, model_key, literal, settings.SEARCH_VECTOR_LIMIT]


def _vector_rows(scope, vector, model_key):
    sql, params = vector_query(scope, vector, model_key)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def candidates(scope, query, *, embedder=None, limit=None):
    """질의의 후보 청크를 RRF 순으로 낸다. 빈 질의(낱말이 하나도 없음)는 임베딩하지 않고 빈 결과다.

    불용어만 있는 질의("어떻게 되나요?")는 키워드 낱말이 없어 키워드 갈래를 건너뛰고 벡터 갈래만 돌린다.
    """
    if not keyword_words.WORD.search(query):
        return SearchResult([], 0, None)
    words = keywords(query)
    embedder = embedder or get_embedder()
    try:
        vector = embedder.embed_query(query)
    except EmbeddingFailed as error:
        raise ProblemError("SEARCH_UNAVAILABLE") from error
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_setting('statement_timeout')")
                previous_timeout = cursor.fetchone()[0]
                cursor.execute("SELECT set_config('statement_timeout', %s, true)", [str(settings.SEARCH_STATEMENT_TIMEOUT_MS)])
            keyword_ids = _keyword_rows(scope, query, words) if words else []
            vector_rows = _vector_rows(scope, vector, embedder.model_key)
            # SET LOCAL은 트랜잭션 단위라 바깥 atomic 안에서는 savepoint를 풀어도 남는다. 성공하면 원래 값으로 되돌린다
            # (실패하면 savepoint 롤백이 GUC도 되돌린다).
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('statement_timeout', %s, true)", [previous_timeout])
    except OperationalError as error:
        # 시간 초과(QueryCanceled)나 연결 오류만 503이다. 코드 오류(ProgrammingError 등)는 그대로 올려 500으로 드러낸다.
        logger.error("검색 질의가 DB에서 실패했습니다", exc_info=error)
        raise ProblemError("SEARCH_UNAVAILABLE") from error
    similarities = {chunk_id: float(similarity) for chunk_id, similarity in vector_rows}
    merged = rrf_merge(keyword_ids, [chunk_id for chunk_id, _ in vector_rows], settings.SEARCH_RRF_K, similarities)
    top = max(similarities.values()) if similarities else None
    return SearchResult(merged[: limit or settings.SEARCH_RESULT_LIMIT], len(keyword_ids), top)
