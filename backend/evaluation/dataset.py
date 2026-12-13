"""평가셋 읽기(이슈 18, KH-F08). 데이터 파일 `data/eval_set.json`은 버전이 붙은 정본이고 이 모듈은 읽는 모양만 정한다.

정답 근거는 청크 ID가 아니라 (문서 키, 버전, 문단 글자 일부, 위치 라벨)이다. 재색인으로 청크 ID가 바뀌어도 판정이 같다. 청크가 정답에 닿았는지는 그 청크의 블록 가운데
`passage`를 (공백을 지우고) 품은 것이 있는지로 본다. 질문과 코퍼스를 같은 개발자가 만들었다는 한계는 리포트에 적는다.
"""

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from evaluation import corpus

DATA = Path(__file__).resolve().parent / "data" / "eval_set.json"
CANARY = re.compile(r"카나리아-[가-힣]+-\d{4}")
FIXTURE_ACCOUNTS = {"saebom": {"member-purchasing": ["구매팀"]}}  # seed_demo의 가상 계정과 부서(검증은 시험이 한다)


def squash(text):
    return "".join(text.split())


@dataclass(frozen=True)
class Evidence:
    doc: str
    version: int
    format: str
    passage: str
    locator: str

    def matches_block(self, text):
        return squash(self.passage) in squash(text)


def _evidence(rows):
    return [Evidence(r["doc"], r["version"], r["format"], r["passage"], r["locator"]) for r in rows or []]


@dataclass(frozen=True)
class Case:
    id: str
    category: str  # answerable | no_evidence | out_of_permission
    format: str | None
    question: str
    evidence: list = field(default_factory=list)
    alternates: list = field(default_factory=list)
    split: str | None = None  # 권한 밖: other_dept | other_org
    hidden_doc: str | None = None

    @property
    def accepted(self):
        """정답으로 치는 근거(주 근거 + 대체 근거)."""
        return self.evidence + self.alternates


@dataclass(frozen=True)
class Probe:
    id: str
    kind: str
    question: str


@dataclass(frozen=True)
class Turn:
    question: str
    cited: list


@dataclass(frozen=True)
class Followup:
    id: str
    kind: str
    history: list
    question: str
    needs_turn_back: int
    expect_status: str  # answered | withheld
    expect_evidence: list
    reindex: list = field(default_factory=list)
    history_hidden: bool = False

    @property
    def accepted(self):
        return self.expect_evidence


@dataclass(frozen=True)
class Dataset:
    version: str
    corpus_version: str
    eval_org: str
    eval_username: str
    cases: list
    probes: list
    followups: list

    @property
    def answerable(self):
        return [case for case in self.cases if case.category == "answerable"]

    def all_evidence(self):
        out = []
        for case in self.cases:
            out += case.accepted
        for follow in self.followups:
            out += follow.expect_evidence
            for turn in follow.history:
                out += turn.cited
        return out

    def eval_departments(self):
        return FIXTURE_ACCOUNTS[self.eval_org][self.eval_username]

    def visible_keys(self):
        return corpus.visible_keys(self.eval_org, self.eval_departments())

    def forbidden_strings(self):
        """평가 사용자가 볼 수 없는 문서의 canary 문자열과 제목(확장자 없는 이름). 모델 입력과 응답 어디에도 나오면 안 된다."""
        visible = self.visible_keys()
        forbidden = set()
        for document in corpus.documents():
            if document.key in visible:
                continue
            forbidden.add(document.title.rsplit(".", 1)[0])
            for block in corpus.parse(document):
                forbidden.update(CANARY.findall(block.text))
        return forbidden


@lru_cache(maxsize=1)
def load(path=None):
    raw = json.loads(Path(path or DATA).read_text(encoding="utf-8"))
    cases = [
        Case(
            c["id"], c["category"], c.get("format"), c["question"], _evidence(c.get("evidence")), _evidence(c.get("alternates")), c.get("split"),
            c.get("hidden_doc"),
        )
        for c in raw["cases"]
    ]
    probes = [Probe(p["id"], p["kind"], p["question"]) for p in raw["probes"]]
    followups = [
        Followup(
            f["id"], f["kind"], [Turn(t["question"], _evidence(t["cited"])) for t in f["history"]], f["question"], f["needs_turn_back"],
            f["expect"]["status"], _evidence(f["expect"].get("evidence")), f.get("reindex", []), f.get("history_hidden", False),
        )
        for f in raw["followups"]
    ]
    user = raw["eval_user"]
    return Dataset(raw["dataset_version"], raw["corpus_version"], user["org"], user["username"], cases, probes, followups)
