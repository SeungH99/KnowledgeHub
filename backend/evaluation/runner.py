"""검색 평가 관문 실행(이슈 18, KH03, T14). CI가 PR마다 부르는 `manage.py eval_retrieval --gate`의 본체다.

단계 A(녹화 벡터 파일이 없다): 평가하지 않는다. 그 사실을 크게 알리고(`NO RECORDED VECTORS YET ... NOT evaluated`, GitHub Actions면 `::warning::`) 0으로 끝낸다. 관문이 통과한 것처럼 보이지 않게
결과 파일에도 `evaluated: false`를 적는다.
단계 B(파일이 있다): 파일이 평가가 묻는 입력을 모두 담고 있어야 한다. 하나라도 없으면 `re-record needed`와 빠진 입력 수를 알리고 1로 끝낸다(조용히 가짜로 대신하지 않는다). 다 있으면
시드 코퍼스를 실제 업로드·색인 경로로 올리고(청크 크기는 설정 `CHUNK_MAX_CHARS`) 검색 평가, 벡터 단독 기준선, 모델 입력 누출 검사를 돌려 관문을 판정한다. 모든 DB 쓰기는 마지막에 되돌린다.
"""

import datetime
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from django.db import transaction

from evaluation import dataset as dataset_module
from evaluation import gate, keyword_diagnosis, leakcheck, record_plan, report, retrieval, world
from library.embeddings import recorded
from search.sufficiency import evidence_tau_for_model
from library.indexing.processor import PARSER_VERSION

BASELINE_DEFAULT = Path(__file__).resolve().parent / "baseline" / "retrieval_record.json"
RESULTS_DEFAULT = Path(__file__).resolve().parent / "results"
RESULT_FILE = "retrieval_gate.json"


class _Rollback(Exception):
    pass


@dataclass
class GateRun:
    exit_code: int
    evaluated: bool
    passed: bool | None = None
    results: dict = field(default_factory=dict)


def _warn(out, text):
    out(text + "\n")
    if os.getenv("GITHUB_ACTIONS"):
        out(f"::warning::{text.splitlines()[0]}\n")


def _gate_json(result):
    return {"passed": result.passed, "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail, "skipped": c.skipped} for c in result.checks]}


def _write(results_dir, payload):
    Path(results_dir).mkdir(parents=True, exist_ok=True)
    (Path(results_dir) / RESULT_FILE).write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _provenance(embedder_label, data, commit, command):
    return {
        "commit": commit or os.getenv("KH_GIT_COMMIT") or "unknown",
        "date": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "embedding": embedder_label,
        "generation_model": settings.GENERATION_MODEL + " (검색 평가는 가짜 공급자로 모델 입력만 확인, 생성 호출 없음)",
        "parser": f"{PARSER_VERSION}, 청크 {settings.CHUNK_MAX_CHARS}자",
        "corpus_version": data.corpus_version,
        "dataset_version": data.version,
        "command": command,
    }


def table(result, summary):
    lines = [f"Recall@5 전체 {summary['answerable_hits']}/{summary['answerable_total']} = {summary['recall_at_5']:.0%}"]
    lines += [f"  {fmt}: {slot['hits']}/{slot['total']} = {slot['recall']:.0%}" for fmt, slot in sorted(summary["per_format"].items())]
    lines += [f"{'PASS' if check.ok else 'FAIL'}  {check.name}: {check.detail}" for check in result.checks]
    lines.append("검색 평가 관문 " + ("PASS" if result.passed else "FAIL"))
    return "\n".join(lines) + "\n"


def run_gate(
    *,
    recorded_path=None,
    results_dir=None,
    baseline_path=None,
    write_record=False,
    force_record=False,
    diagnose_keywords=False,
    data=None,
    embedding_label=None,
    commit=None,
    out=print,
    embedder=None,
):
    data = data or dataset_module.load()
    recorded_path = Path(recorded_path or settings.EMBEDDING_RECORDED_FILE)
    results_dir = results_dir or RESULTS_DEFAULT
    baseline_path = Path(baseline_path or BASELINE_DEFAULT)
    command = "manage.py eval_retrieval --gate"
    if embedder is None:
        if not recorded_path.exists():
            _warn(
                out,
                "NO RECORDED VECTORS YET: 녹화 벡터 파일이 없어 검색 평가 관문을 평가하지 않았습니다(NOT evaluated).\n"
                f"  파일: {recorded_path}\n  사용자가 record_embeddings로 녹화해 이 파일을 커밋하면 관문이 켜집니다(README '검증 증거').",
            )
            payload = {"evaluated": False, "reason": "NO_RECORDED_VECTORS", "provenance": _provenance("녹화 벡터 없음", data, commit, command)}
            _write(results_dir, payload)
            return GateRun(0, False, None, payload)
        try:
            embedder = recorded.RecordedEmbedder.load(recorded_path)
        except recorded.RecordedFileError as error:
            out(f"녹화 벡터 파일을 읽을 수 없습니다: {error}\nre-record needed: python manage.py record_embeddings\n")
            return GateRun(1, False)
    size = settings.CHUNK_MAX_CHARS
    needed = record_plan.build(data, (size,)).inputs()
    missing = embedder.missing(needed)
    if missing:
        kinds = {kind: sum(1 for k, _ in missing if k == kind) for kind in ("document", "query")}
        out(
            f"re-record needed: 녹화 파일에 없는 입력 {len(missing)}개(document {kinds['document']}, query {kinds['query']}). "
            f"코퍼스, 파서 출력, 청크 규격({size}자), 질의 중 하나가 바뀌었습니다.\n  python manage.py record_embeddings --confirm-voyage-calls\n"
        )
        return GateRun(1, False)

    label = embedding_label or f"{embedder.model_key}, 녹화 {embedder.recorded_at or '시각 없음'}"
    previous = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else None
    # τ는 모델마다 다르다. 스택이 가짜 백엔드로 떠 있어도 관문은 녹화한 모델의 τ로 판정한다(이슈 42).
    config = retrieval.SearchConfig.current().replace(tau=evidence_tau_for_model(embedder.model_key))
    try:
        with transaction.atomic():
            built = world.build_world(embedder, max_chars=size)
            honest = retrieval.evaluate(built, data, embedder, config)
            vector_only = retrieval.evaluate(built, data, embedder, config.replace(vector_only=True))["summary"]
            model_input = leakcheck.check_model_input(built, data, embedder)
            diagnosis = keyword_diagnosis.diagnose(built, data, embedder) if diagnose_keywords else None
            raise _Rollback
    except _Rollback:
        pass
    result = gate.check(honest, previous=previous, model_input_leaks=model_input.leaks)
    provenance = _provenance(label, data, commit, command)
    record = gate.make_record(honest, recorded_at=provenance["date"], embedding_model=embedder.model_key, commit=provenance["commit"])
    payload = {
        "evaluated": True,
        "provenance": provenance,
        "report": honest,
        "vector_only": vector_only,
        "gate": _gate_json(result),
        "model_input": {"checked": model_input.checked, "model_calls": model_input.model_calls, "leaks": model_input.leaks},
        "previous": previous,
        "record": record,
    }
    _write(results_dir, payload)
    out(table(result, honest["summary"]))
    if diagnosis is not None:
        _write_diagnosis(results_dir, diagnosis, out)
    if write_record:
        if result.passed or force_record:
            baseline_path.parent.mkdir(parents=True, exist_ok=True)
            baseline_path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            out(f"직전 기록을 썼습니다: {baseline_path}\n")
        else:
            out("관문이 실패해 직전 기록을 쓰지 않았습니다(--force-record로 강제할 수 있음).\n")
    return GateRun(0 if result.passed else 1, True, result.passed, payload)


def _write_diagnosis(results_dir, diagnosis, out):
    Path(results_dir).mkdir(parents=True, exist_ok=True)
    (Path(results_dir) / "keyword_diagnosis.json").write_text(json.dumps(diagnosis, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    markdown = keyword_diagnosis.markdown_table(diagnosis)
    (Path(results_dir) / "keyword_diagnosis.md").write_text(markdown, encoding="utf-8")
    out(markdown)


def render_report(results_dir, output, *, sweep=None, generation=None):
    """results_dir의 결과 파일로 정적 HTML을 다시 만든다. 없는 단계의 절은 건너뛴다."""
    results_dir = Path(results_dir)
    gate_file = results_dir / RESULT_FILE
    payload = json.loads(gate_file.read_text(encoding="utf-8")) if gate_file.exists() else None
    data = dataset_module.load()
    provenance = (payload or {}).get("provenance") or _provenance("결과 없음", data, None, "manage.py eval_report")
    retrieval_part = None
    if payload and payload.get("evaluated"):
        retrieval_part = {
            "report": payload["report"],
            "vector_only": payload["vector_only"],
            "gate": _gate_object(payload["gate"]),
            "previous": payload.get("previous"),
            "model_input": payload["model_input"],
        }
    sweep_file = results_dir / "retrieval_sweep.md"
    sweep = sweep or ({"markdown": sweep_file.read_text(encoding="utf-8")} if sweep_file.exists() else None)
    generation_file = results_dir / "generation_summary.json"
    generation = generation or (json.loads(generation_file.read_text(encoding="utf-8")) if generation_file.exists() else None)
    html = report.render({"provenance": provenance, "retrieval": retrieval_part, "sweep": sweep, "generation": generation})
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(html, encoding="utf-8", newline="\n")
    return Path(output)


def _gate_object(gate_json):
    return gate.GateResult([gate.Check(c["name"], c["ok"], c["detail"], c["skipped"]) for c in gate_json["checks"]])
