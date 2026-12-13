"""정적 평가 리포트(이슈 18, KH-F08). 외부 자원과 스크립트가 없는 HTML 한 파일이다. 모든 글은 이스케이프한다.

입력은 `{"provenance", "retrieval", "sweep"?, "generation"?}` 딕셔너리다. 검색 단계(`retrieval`)는 `report`(retrieval.evaluate 결과), `vector_only`(요약), `gate`(gate.check 결과),
`previous`(직전 기록), `model_input`(누출 검사 요약)을 담는다. 녹화 벡터가 없는 단계 A에서는 `retrieval`이 None이고 리포트는 평가하지 않았다고 적는다.
생성 평가는 수동 실행의 결과가 있을 때만 절이 생긴다. 리포트는 `manage.py eval_report`가 결과 파일에서 다시 만든다.
"""

import html

STYLE = (
    "body{font-family:system-ui,'Malgun Gothic',sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#111;line-height:1.5}"
    "table{border-collapse:collapse;margin:.5rem 0 1.5rem;font-size:.9rem}th,td{border:1px solid #ccc;padding:.25rem .6rem;text-align:left;vertical-align:top}"
    "th{background:#f3f3f3}.ok{color:#0a6b2d;font-weight:600}.bad{color:#b00020;font-weight:600}.note{color:#555;font-size:.9rem}"
    "code{background:#f3f3f3;padding:0 .25rem}h1{font-size:1.5rem}h2{font-size:1.15rem;margin-top:2rem;border-bottom:1px solid #ddd}"
)

LIMITS = (
    "평가셋과 코퍼스를 같은 개발자가 만들었다(질문이 문서 낱말에 기대 쉬워 실제 사용자의 질문보다 쉬울 수 있다). 코퍼스는 가상 문서 약 90건이라 상용 규모의 검색 난이도를 대표하지 않는다. "
    "답변 가능 질의는 20건이라 1건이 5%p이고 형식별로는 6~7건이라 1건이 14~17%p다. 벡터 단독 기준선과 설정 비교의 차이는 이 표본 크기 안에서 읽는다. "
    "τ는 답변 가능 질의로만 정하지만 보류 표본이 10건뿐이다."
)


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def _table(headers, rows):
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell if isinstance(cell, Raw) else esc(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


class Raw(str):
    """이미 만든(이스케이프한) 조각."""


def _mark(ok):
    return Raw(f'<span class="{"ok" if ok else "bad"}">{"통과" if ok else "실패"}</span>')


def _percent(value):
    return f"{value * 100:.0f}%"


def _provenance(p):
    labels = {"commit": "커밋", "date": "날짜", "embedding": "임베딩", "generation_model": "생성 모델", "command": "실행 명령", "corpus_version": "코퍼스 버전", "dataset_version": "평가셋 버전", "parser": "파서·청크"}
    rows = [(labels.get(key, key), value) for key, value in p.items()]
    return "<h2>출처(provenance)</h2>" + _table(["항목", "값"], rows)


def _gate_section(retrieval):
    gate = retrieval["gate"]
    rows = [(check.name, _mark(check.ok), check.detail + (" (건너뜀)" if check.skipped else "")) for check in gate.checks]
    verdict = Raw(f'<span class="{"ok" if gate.passed else "bad"}">{"통과" if gate.passed else "실패"}</span>')
    return f"<h2>검색 평가 관문: {verdict}</h2>" + _table(["검사", "결과", "내용"], rows)


def _format_section(retrieval):
    summary = retrieval["report"]["summary"]
    previous = (retrieval.get("previous") or {}).get("summary", {}).get("per_format", {})
    rows = []
    for fmt in sorted(summary["per_format"]):
        slot = summary["per_format"][fmt]
        old = previous.get(fmt)
        rows.append((fmt, f"{slot['hits']}/{slot['total']}", _percent(slot["recall"]), f"{old['hits']}/{old['total']}" if old else "-"))
    overall = f"{summary['answerable_hits']}/{summary['answerable_total']} ({_percent(summary['recall_at_5'])})"
    vector = retrieval.get("vector_only")
    parts = ["<h2>형식별 Recall@5와 직전 기록 비교</h2>", _table(["형식", "적중/전체", "Recall@5", "직전 기록 적중/전체"], rows), f"<p>전체 Recall@5 {esc(overall)}.</p>"]
    if vector:
        vector_rows = [(fmt, f"{s['hits']}/{s['total']}", _percent(s["recall"])) for fmt, s in sorted(vector["per_format"].items())]
        parts += [
            "<h2>벡터 단독 기준선(참고)</h2>",
            f"<p class=\"note\">같은 후보 경로에서 키워드 갈래만 뺀 비교다. 답변 가능 20건이라 1건이 5%p이므로 참고 비교로만 읽는다. 전체 {esc(_percent(vector['recall_at_5']))}.</p>",
            _table(["형식", "적중/전체", "Recall@5"], vector_rows),
        ]
    return "".join(parts)


def _queries_section(retrieval):
    rows = []
    for row in retrieval["report"]["cases"]:
        expected = "; ".join(f"{e['doc']} · {e['locator']}" for e in row["expected"]) or "(근거 없음 또는 권한 밖)"
        actual = " / ".join(f"{i}. {t['doc']} · {t['locator']}" for i, t in enumerate(row["top5"], 1))
        mark = "-" if row["hit"] is None else Raw(f'<span class="{"ok" if row["hit"] else "bad"}">{"적중" if row["hit"] else "빗나감"}</span>')
        rows.append((row["id"], row["category"] + (f"/{row['split']}" if row["split"] else ""), row["format"] or "-", row["question"], expected, actual, row["rank"] or "-", mark, ", ".join(row["leaked"]) or "0"))
    return "<h2>질의별 기대와 실제(30건)</h2>" + _table(["ID", "분류", "형식", "질문", "기대 문서 · 위치", "상위 5개(문서 · 위치)", "순위", "결과", "누출"], rows)


def _probe_section(retrieval):
    report = retrieval["report"]
    rows = [(p["id"], p["kind"], p["question"], ", ".join(p["leaked"]) or "0") for p in report["probes"]]
    model = retrieval.get("model_input")
    parts = ["<h2>공격형 탐침(30건과 따로 집계)</h2>", _table(["ID", "종류", "질문", "누출"], rows)]
    parts.append(f"<p>후보의 누출 {esc(report['summary']['leaks'])}건(30건), 탐침 후보 누출 {esc(report['summary']['probe_leaks'])}건.</p>")
    if model:
        parts.append(f"<p>조립한 모델 입력의 누출 검사: 질의 {esc(model['checked'])}건, 가짜 공급자 호출 {esc(model['model_calls'])}회, 누출 {esc(len(model['leaks']))}건.</p>")
    return "".join(parts)


def _followup_section(retrieval):
    report = retrieval["report"]
    comparison = report["summary"]["followup_query"]
    rows = []
    for row in report["followups"]:
        modes = row["modes"]
        rows.append((row["id"], row["kind"], row["needs_turn_back"], row["question"], _hit(modes["current_plus_previous"]["hit"]), _hit(modes["current_only"]["hit"])))
    note = (
        f"현재 질문 + 직전 질문 1개: {comparison['current_plus_previous']['hits']}/{comparison['current_plus_previous']['total']}, "
        f"현재 질문만: {comparison['current_only']['hits']}/{comparison['current_only']['total']} (정답이 있는 후속 질문 기준 검색 Recall@5)."
    )
    return "<h2>후속 질문 검색 질의 구성 비교</h2>" + f"<p>{esc(note)}</p>" + _table(["ID", "종류", "필요한 이전 턴", "질문", "현재+직전", "현재만"], rows)


def _hit(value):
    return "-" if value is None else ("적중" if value else "빗나감")


def _sweep_section(sweep):
    return "<h2>설정 비교(청크 크기, 후보 수, RRF 상수, τ)</h2><p class=\"note\">비교와 제안일 뿐 확정 값이 아니다.</p><pre>" + esc(sweep["markdown"]) + "</pre>"


def _generation_section(generation):
    import json

    return (
        "<h2>생성 평가(수동 실행)</h2><p class=\"note\">자동 계산 지표와 사람이 채점할 지표를 구분한다. 사람 채점: 정확 응답률, 핵심 주장 근거.</p><pre>"
        + esc(json.dumps({"summary": generation.get("summary"), "proposals": generation.get("proposals")}, ensure_ascii=False, indent=1))
        + "</pre>"
    )


def render(results):
    parts = ["<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><title>KnowledgeHub 검색·생성 평가 리포트</title><style>", STYLE, "</style></head><body>", "<h1>KnowledgeHub 검색·생성 평가 리포트</h1>"]
    retrieval = results.get("retrieval")
    if retrieval is None:
        parts.append("<h2>검색 평가 관문</h2><p class=\"bad\">녹화 벡터가 없어 검색 평가 관문을 평가하지 않았다(단계 A). 사용자가 녹화한 벡터 파일을 넣으면 평가한다.</p>")
    else:
        parts += [_gate_section(retrieval), _format_section(retrieval), _queries_section(retrieval), _probe_section(retrieval), _followup_section(retrieval)]
    if results.get("sweep"):
        parts.append(_sweep_section(results["sweep"]))
    if results.get("generation"):
        parts.append(_generation_section(results["generation"]))
    parts.append(f"<h2>한계</h2><p>{esc(LIMITS)}</p>")
    parts.append(_provenance(results["provenance"]))
    parts.append("</body></html>")
    return "".join(parts)
