"""키워드 갈래 진단(이슈 43). 답변 가능 질의마다 질의에서 뽑은 낱말, 낱말마다 걸리는 청크 수, 키워드 적중 수, 정답 청크의 키워드·벡터·RRF 순위를 낸다.

점수를 매기는 도구가 아니라 잡음을 보는 도구다. 실제 하이브리드 경로(`search.api.candidates`, ACL 먼저)를 쓰고 낱말별 청크 수도 같은 ACL 조각 위에서 센다.
순위는 후보 수 상한(키워드 + 벡터)까지 모두 받아 계산하므로 결과 상위 20개 밖의 순위도 보인다.
`keyword_hits`의 뜻은 `search.hybrid.SearchResult`에 한 곳에 적혀 있다: 키워드 갈래가 찾은 청크 수(상한 `SEARCH_KEYWORD_LIMIT`).
"""

from django.conf import settings

from evaluation import retrieval
from library.documents.models import Chunk
from search import hybrid
from search.api import candidates


def _matched(words, text):
    lowered = text.lower()
    return [word for word in words if word.lower() in lowered]


def _row(world, scope, embedder, case):
    words = hybrid.keywords(case.question)
    result = candidates(scope, case.question, embedder=embedder, limit=settings.SEARCH_KEYWORD_LIMIT + settings.SEARCH_VECTOR_LIMIT)
    ranked = retrieval.describe(world, [item.chunk_id for item in result.candidates])
    position = retrieval.rank_of(case.accepted, ranked)
    row = {
        "id": case.id,
        "format": case.format,
        "question": case.question,
        "words": words,
        "word_counts": hybrid.word_chunk_counts(scope, words),
        "keyword_hits": result.keyword_hits,
        "keyword_rank": None,
        "vector_rank": None,
        "rrf_rank": position,
        "matched_words": [],
        "ahead_matched_counts": [],
    }
    if position is None:
        return row
    expected = result.candidates[position - 1]
    row["keyword_rank"], row["vector_rank"] = expected.keyword_rank, expected.vector_rank
    texts = dict(Chunk.objects.filter(id__in=[item.chunk_id for item in result.candidates]).values_list("id", "text"))
    row["matched_words"] = _matched(words, texts[expected.chunk_id])
    if expected.keyword_rank is not None:
        ahead = sorted((item for item in result.candidates if item.keyword_rank is not None and item.keyword_rank < expected.keyword_rank), key=lambda item: item.keyword_rank)
        row["ahead_matched_counts"] = [len(_matched(words, texts[item.chunk_id])) for item in ahead]
    return row


def diagnose(world, data, embedder):
    """답변 가능 질의마다 한 줄(딕셔너리). JSON으로 저장할 수 있다."""
    scope = world.scope(data.eval_username)
    return [_row(world, scope, embedder, case) for case in data.cases if case.category == "answerable"]


def _cell(value):
    return "-" if value is None else str(value)


def markdown_table(rows):
    lines = [
        "| 질의 | 낱말:청크 수 | 키워드 적중 | 정답 낱말 적중 | 키워드 순위 | 벡터 순위 | RRF 순위 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        counts = " ".join(f"{word}:{count}" for word, count in row["word_counts"].items())
        matched = f"{len(row['matched_words'])}/{len(row['words'])}" if row["rrf_rank"] is not None else "-"
        lines.append(
            f"| {row['id']} | {counts} | {row['keyword_hits']} | {matched} | {_cell(row['keyword_rank'])} | {_cell(row['vector_rank'])} | {_cell(row['rrf_rank'])} |"
        )
    return "\n".join(lines) + "\n"
