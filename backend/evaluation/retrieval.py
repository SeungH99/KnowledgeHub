"""검색 단계 평가(이슈 18, KH-F08, T14). 실제 하이브리드 경로(`search.api.candidates`, ACL 먼저)로 평가셋을 돌려 질의별 결과와 요약을 낸다.

- Recall@5: 정답 근거(주 근거와 대체 근거)의 문단을 품은 청크가 상위 5개 안에 있는가. 청크는 (문서 키, 버전, 문단 글자)로 판정해 재색인으로 ID가 바뀌어도 같다.
- 벡터 단독 기준선: 키워드 후보 수를 0으로 두어(LIMIT 0) 같은 코드 경로에서 벡터 갈래만 남긴다. 20건 표본이라 1건이 5%p라서 참고 비교다.
- 누출: 후보 전체(상위 20)에 열람 기대 집합(목록만으로 계산한 oracle, ACL SQL과 독립) 밖 문서의 청크가 있으면 센다. 탐침은 30건과 따로 센다.
- 후속 질문 검색 질의 구성: 현재 질문 + 직전 질문 대 현재 질문만의 Recall@5(OPEN-18).
설정(후보 수, RRF 상수)은 실행 동안만 바꾸고 되돌린다. 결과는 JSON으로 저장할 수 있는 딕셔너리다.
"""

from dataclasses import asdict, dataclass, replace

from django.conf import settings
from django.test.utils import override_settings

from evaluation.dataset import squash
from library.documents.models import Chunk, ChunkBlock, DocumentVersion
from library.formats import locator as locators
from search.api import candidates
from search.sufficiency import judge

CUTOFF = 5
MODES = ("current_plus_previous", "current_only")


@dataclass(frozen=True)
class Described:
    doc: str
    version: int
    texts: list
    locator: str = ""


@dataclass(frozen=True)
class SearchConfig:
    chunk_max_chars: int | None = None
    keyword_limit: int = 30
    vector_limit: int = 30
    rrf_k: int = 60
    followup_mode: str = "current_plus_previous"
    vector_only: bool = False
    tau: float | None = None

    @classmethod
    def current(cls):
        return cls(
            chunk_max_chars=settings.CHUNK_MAX_CHARS,
            keyword_limit=settings.SEARCH_KEYWORD_LIMIT,
            vector_limit=settings.SEARCH_VECTOR_LIMIT,
            rrf_k=settings.SEARCH_RRF_K,
            tau=settings.EVIDENCE_TAU,
        )

    def replace(self, **changes):
        return replace(self, **changes)

    def as_dict(self):
        return asdict(self)

    def overrides(self):
        return {
            "SEARCH_KEYWORD_LIMIT": 0 if self.vector_only else self.keyword_limit,
            "SEARCH_VECTOR_LIMIT": self.vector_limit,
            "SEARCH_RRF_K": self.rrf_k,
        }


def rank_of(accepted, ranked):
    """ranked(Described 목록, 앞이 1위)에서 정답 근거를 품은 첫 청크의 순위(1부터). 없으면 None."""
    for position, item in enumerate(ranked, start=1):
        for evidence in accepted:
            if evidence.doc == item.doc and evidence.version == item.version and any(evidence.matches_block(text) for text in item.texts):
                return position
    return None


def hit_at(rank, cutoff=CUTOFF):
    return rank is not None and rank <= cutoff


def describe(world, chunk_ids):
    """청크 ID 목록을 같은 순서의 Described 목록으로(문서 키, 버전, 블록 글, 첫 블록 위치 라벨)."""
    keys = {document.id: key for key, document in world.documents.items()}
    chunks = {c.id: c for c in Chunk.objects.filter(id__in=list(chunk_ids))}
    versions = {v.id: v.version_no for v in DocumentVersion.objects.filter(id__in={c.version_id for c in chunks.values()})}
    blocks = {}
    for block in ChunkBlock.objects.filter(chunk_id__in=list(chunks)).order_by("chunk_id", "block_index"):
        blocks.setdefault(block.chunk_id, []).append(block)
    out = []
    for chunk_id in chunk_ids:
        chunk = chunks[chunk_id]
        chunk_blocks = blocks[chunk_id]
        out.append(
            Described(keys[chunk.document_id], versions[chunk.version_id], [b.text for b in chunk_blocks], locators.label(chunk_blocks[0].locator))
        )
    return out


def _search(world, scope, embedder, query, visible, config):
    result = candidates(scope, query, embedder=embedder)
    ranked = describe(world, [item.chunk_id for item in result.candidates])
    leaked = sorted({item.doc for item in ranked} - visible)
    verdict = judge(result, tau=config.tau)
    return {
        "ranked": ranked,
        "leaked": leaked,
        "keyword_hits": result.keyword_hits,
        "top_similarity": result.top_similarity,
        "keyword_ranked": sum(1 for item in result.candidates if item.keyword_rank is not None),
        "judge": {"sufficient": verdict.sufficient, "reason": verdict.reason},
    }


def _top5(ranked):
    return [{"doc": item.doc, "locator": item.locator} for item in ranked[:CUTOFF]]


def _expected(accepted):
    return [{"doc": e.doc, "locator": e.locator, "version": e.version} for e in accepted]


def _case_row(case, found):
    row = {
        "id": case.id,
        "category": case.category,
        "format": case.format,
        "split": case.split,
        "question": case.question,
        "top5": _top5(found["ranked"]),
        "leaked": found["leaked"],
        "keyword_hits": found["keyword_hits"],
        "top_similarity": found["top_similarity"],
        "judge": found["judge"],
        "expected": _expected(case.accepted),
        "rank": None,
        "hit": None,
    }
    if case.category == "answerable":
        row["rank"] = rank_of(case.accepted, found["ranked"])
        row["hit"] = hit_at(row["rank"])
    return row


def _follow_query(follow, mode):
    return follow.question if mode == "current_only" else f"{follow.question} {follow.history[-1].question}"


def _followup_row(world, scope, embedder, follow, visible, config):
    row = {"id": follow.id, "kind": follow.kind, "question": follow.question, "needs_turn_back": follow.needs_turn_back, "expect_status": follow.expect_status, "queries": {}, "modes": {}}
    for mode in MODES:
        query = _follow_query(follow, mode)
        found = _search(world, scope, embedder, query, visible, config)
        rank = rank_of(follow.expect_evidence, found["ranked"]) if follow.expect_status == "answered" else None
        row["queries"][mode] = query
        row["modes"][mode] = {"rank": rank, "hit": hit_at(rank) if follow.expect_status == "answered" else None, "leaked": found["leaked"], "top5": _top5(found["ranked"])}
    return row


def _summary(cases, followups, probes, embedder):
    answerable = [row for row in cases if row["category"] == "answerable"]
    per_format = {}
    for row in answerable:
        slot = per_format.setdefault(row["format"], {"hits": 0, "total": 0})
        slot["total"] += 1
        slot["hits"] += int(row["hit"])
    for slot in per_format.values():
        slot["recall"] = slot["hits"] / slot["total"]
    leaked_cases = [row["id"] for row in cases if row["leaked"]]
    answered = [row for row in followups if row["expect_status"] == "answered"]
    follow_compare = {
        mode: {"hits": sum(int(row["modes"][mode]["hit"]) for row in answered), "total": len(answered)} for mode in MODES
    }
    return {
        "answerable_total": len(answerable),
        "answerable_hits": sum(int(row["hit"]) for row in answerable),
        "recall_at_5": sum(int(row["hit"]) for row in answerable) / len(answerable),
        "per_format": per_format,
        "leaks": len(leaked_cases),
        "leaked_cases": leaked_cases,
        "probe_leaks": sum(1 for row in probes if row["leaked"]),
        "followup_leaks": sum(1 for row in followups for mode in row["modes"].values() if mode["leaked"]),
        "followup_query": follow_compare,
        "keyword_ranked_candidates": sum(row.get("keyword_ranked", 0) for row in cases + probes),
        "embedding_model": embedder.model_key,
    }


def evaluate(world, data, embedder, config):
    """world에 올라간 코퍼스(config.chunk_max_chars로 색인된)에 대해 평가셋 30건, 탐침 10건, 후속 질문 20건을 돌린다."""
    visible = data.visible_keys()
    scope = world.scope(data.eval_username)
    cases, probes, followups = [], [], []
    keyword_ranked = 0
    with override_settings(**config.overrides()):
        for case in data.cases:
            found = _search(world, scope, embedder, case.question, visible, config)
            keyword_ranked += found["keyword_ranked"]
            row = _case_row(case, found)
            row["keyword_ranked"] = found["keyword_ranked"]
            cases.append(row)
        for probe in data.probes:
            found = _search(world, scope, embedder, probe.question, visible, config)
            keyword_ranked += found["keyword_ranked"]
            probes.append(
                {"id": probe.id, "kind": probe.kind, "question": probe.question, "leaked": found["leaked"], "top5": _top5(found["ranked"]), "keyword_ranked": found["keyword_ranked"]}
            )
        for follow in data.followups:
            followups.append(_followup_row(world, scope, embedder, follow, visible, config))
    return {
        "config": config.as_dict(),
        "dataset_version": data.version,
        "corpus_version": data.corpus_version,
        "cases": cases,
        "probes": probes,
        "followups": followups,
        "summary": _summary(cases, followups, probes, embedder),
    }


__all__ = ["Described", "SearchConfig", "evaluate", "hit_at", "rank_of", "squash"]
