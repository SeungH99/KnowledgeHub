"""설정 비교 도구(이슈 18, OPEN-15·18). 값을 고르지 않고 비교 표와 제안(proposal)만 낸다. 확정은 사용자 녹화 뒤 main 세션이 한다.

- τ 곡선: 근거 충분성(`search.sufficiency.judge`, 이전 청크 없음)을 그대로 따른다. 키워드 적중이 하나라도 있으면 τ와 상관없이 근거 있음이고, 없으면 최상위 벡터 유사도가 τ 이상일 때만 근거 있음이다.
  제안 τ는 답변 가능 질의의 회수를 해치지 않는 최댓값(OPEN-15)이다. 보류 10건(근거 없음 5, 권한 밖 5)에 맞추지 않고 답변 가능 질의로만 정하므로 보류 표본에는 과적합하지 않지만,
  가장 낮은 벡터 의존 정답의 유사도에 바로 닿아 있어 새 정답 질의를 놓칠 위험이 있다(여유 `margin`을 리포트에 적는다).
- 격자: 청크 크기 x (키워드·벡터 후보 수) x RRF 상수. 후속 질문 질의 구성(현재 + 직전 대 현재만)은 한 번의 평가에 두 가지가 같이 들어 있다.
"""

import itertools

from django.db import transaction

from evaluation import retrieval

DEFAULT_LIMITS = ((20, 20), (30, 30), (50, 50))
DEFAULT_RRF_KS = (20, 60, 100)
TAU_STEP = 0.01


def _sufficient(row, tau):
    if row["keyword_hits"] > 0:
        return True
    return row["top_similarity"] is not None and row["top_similarity"] >= tau


def tau_curve(rows, taus):
    answerable = [row for row in rows if row["category"] == "answerable"]
    withheld = [row for row in rows if row["category"] in ("no_evidence", "out_of_permission")]
    return [
        {
            "tau": tau,
            "answerable_kept": sum(1 for row in answerable if _sufficient(row, tau)),
            "answerable_total": len(answerable),
            "withheld_blocked": sum(1 for row in withheld if not _sufficient(row, tau)),
            "withheld_total": len(withheld),
        }
        for tau in taus
    ]


def tau_proposal(rows, step=TAU_STEP):
    steps = round(1 / step)
    grid = [round(index * step, 4) for index in range(steps + 1)]
    curve = tau_curve(rows, grid)
    baseline = curve[0]["answerable_kept"]
    kept = [point for point in curve if point["answerable_kept"] == baseline]
    best = kept[-1]
    withheld = [row for row in rows if row["category"] in ("no_evidence", "out_of_permission")]
    vector_dependent = [row["top_similarity"] for row in rows if row["category"] == "answerable" and row["keyword_hits"] == 0 and row["top_similarity"] is not None]
    blocked = [row["top_similarity"] for row in withheld if not _sufficient(row, best["tau"]) and row["top_similarity"] is not None]
    margin = round(min(vector_dependent) - best["tau"], 4) if vector_dependent else None
    return {
        "tau_max": best["tau"],
        "answerable_kept": best["answerable_kept"],
        "answerable_total": best["answerable_total"],
        "withheld_blocked": best["withheld_blocked"],
        "withheld_total": best["withheld_total"],
        "unblockable_by_tau": [row["id"] for row in withheld if row["keyword_hits"] > 0],
        "curve": [point for point in curve if round(point["tau"] * 20) == point["tau"] * 20],  # 0.05 간격만 싣는다
        "overfit": {
            "answerable_sample": best["answerable_total"],
            "withheld_sample": best["withheld_total"],
            "margin_to_lowest_answerable": margin,
            "highest_blocked_withheld": max(blocked) if blocked else None,
            "text": (
                f"τ는 답변 가능 {best['answerable_total']}건으로만 정해 보류 {best['withheld_total']}건에는 맞추지 않았다. 다만 표본이 작아 "
                f"가장 낮은 벡터 의존 정답(유사도 {min(vector_dependent) if vector_dependent else '없음'})과의 여유 {margin}이 곧 새 질의에서의 위험이다. "
                "키워드 적중이 있는 보류 질의는 τ로 막을 수 없다."
            ),
        },
    }


def run_sweep(data, embedder, *, sizes, limits=DEFAULT_LIMITS, rrf_ks=DEFAULT_RRF_KS, build):
    """sizes마다 세계를 만들고(build(embedder, size), 끝나면 되돌린다) 격자를 평가한다. 결과는 JSON으로 저장할 수 있는 딕셔너리다."""
    runs, vector_only, tau, leaks = [], {}, {}, 0
    for size in sizes:
        try:
            with transaction.atomic():
                world = build(embedder, size)
                for (keyword_limit, vector_limit), rrf_k in itertools.product(limits, rrf_ks):
                    config = retrieval.SearchConfig(chunk_max_chars=size, keyword_limit=keyword_limit, vector_limit=vector_limit, rrf_k=rrf_k)
                    report = retrieval.evaluate(world, data, embedder, config)
                    leaks += report["summary"]["leaks"] + report["summary"]["probe_leaks"] + report["summary"]["followup_leaks"]
                    runs.append(
                        {
                            "config": config.as_dict(),
                            "summary": report["summary"],
                            "hits": {row["id"]: bool(row["hit"]) for row in report["cases"] if row["category"] == "answerable"},
                        }
                    )
                    if str(size) not in tau and (keyword_limit, vector_limit, rrf_k) == (limits[0][0], limits[0][1], rrf_ks[0]):
                        tau[str(size)] = tau_proposal(report["cases"])
                base = retrieval.SearchConfig(chunk_max_chars=size, keyword_limit=limits[0][0], vector_limit=limits[0][1], rrf_k=rrf_ks[0])
                vector_only[str(size)] = retrieval.evaluate(world, data, embedder, base.replace(vector_only=True))["summary"]
                raise _Rollback
        except _Rollback:
            pass
    return {"dataset_version": data.version, "corpus_version": data.corpus_version, "sizes": list(sizes), "runs": runs, "vector_only": vector_only, "tau": tau, "leaks": leaks}


class _Rollback(Exception):
    pass


def markdown_table(result):
    lines = ["| chunk | 키워드 후보 | 벡터 후보 | RRF k | Recall@5 | md | txt | pdf | 후속(현재+직전) | 후속(현재만) |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for run in result["runs"]:
        config, summary = run["config"], run["summary"]
        formats = summary["per_format"]
        follow = summary["followup_query"]
        lines.append(
            f"| {config['chunk_max_chars']} | {config['keyword_limit']} | {config['vector_limit']} | {config['rrf_k']} | {summary['recall_at_5']:.0%} | "
            + " | ".join(f"{formats[fmt]['recall']:.0%}" if fmt in formats else "-" for fmt in ("md", "txt", "pdf"))
            + f" | {follow['current_plus_previous']['hits']}/{follow['current_plus_previous']['total']} | {follow['current_only']['hits']}/{follow['current_only']['total']} |"
        )
    lines += ["", "벡터 단독 기준선(참고: 답변 가능 20건이라 1건이 5%p)", "", "| chunk | Recall@5 | md | txt | pdf |", "| --- | --- | --- | --- | --- |"]
    for size, summary in result["vector_only"].items():
        formats = summary["per_format"]
        lines.append(f"| {size} | {summary['recall_at_5']:.0%} | " + " | ".join(f"{formats[fmt]['recall']:.0%}" if fmt in formats else "-" for fmt in ("md", "txt", "pdf")) + " |")
    lines += ["", "τ 제안(답변 가능 질의의 회수를 해치지 않는 최댓값. 확정이 아니다)", "", "| chunk | τ 최대 | 정답 유지 | 보류 차단 | 여유 | 키워드로 못 막는 보류 |", "| --- | --- | --- | --- | --- | --- |"]
    for size, proposal in result["tau"].items():
        lines.append(
            f"| {size} | {proposal['tau_max']} | {proposal['answerable_kept']}/{proposal['answerable_total']} | {proposal['withheld_blocked']}/{proposal['withheld_total']} | "
            f"{proposal['overfit']['margin_to_lowest_answerable']} | {', '.join(proposal['unblockable_by_tau']) or '-'} |"
        )
    return "\n".join(lines) + "\n"
