"""시드 코퍼스(이슈 18): 가상 회사 새봄유통·한빛유통의 허구 문서. 파일은 `files/`, 목록과 열람 범위는 `manifest.json`이다.

여러 부서(구매팀·영업팀)와 다른 조직(한빛유통)의 문서를 두어 권한 밖 사례를 만든다. 방해 문단(국내·해외 출장 정산, 계약서 10년과 구매 요청서 5년), 지시를
주입한 문서(`notice`), 열람자가 볼 수 없는 문서의 canary 문자열을 갖는다. 평가 도구는 이 파일들을 업로드 경로(업로드 -> 색인 작업 -> 워커 처리)로 올린다.

`visible_keys`는 DB와 ACL SQL을 거치지 않고 목록만으로 계산한 기대 열람 집합이다. 누출 검사의 기준(oracle)이라 `search.acl`과 독립이어야 한다.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from library.formats import registry

ROOT = Path(__file__).resolve().parent
FILES = ROOT / "files"
MANIFEST = ROOT / "manifest.json"
DISTRACTOR_MANIFEST = ROOT / "manifest_distractors.json"  # distractors.py가 만든다(build_distractors)


@dataclass(frozen=True)
class CorpusDocument:
    key: str
    org: str  # "saebom" | "hanbit"
    path: str  # 조직 안 폴더 경로와 파일 이름(업로드의 relative_path)
    file: str
    visibility: str  # "ORG" | "DEPARTMENTS"
    departments: tuple

    @property
    def format(self):
        return self.file.rsplit(".", 1)[1]

    @property
    def title(self):
        return self.path.rsplit("/", 1)[-1]

    @property
    def path_on_disk(self):
        return FILES / self.file


@lru_cache(maxsize=1)
def _manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def corpus_version():
    return _manifest()["corpus_version"]


@lru_cache(maxsize=1)
def _distractor_manifest():
    return json.loads(DISTRACTOR_MANIFEST.read_text(encoding="utf-8"))


def documents():
    """핵심 문서(손으로 씀)와 방해 문서(distractors.py가 만듦)의 목록."""
    rows = _manifest()["documents"] + _distractor_manifest()["documents"]
    return [CorpusDocument(d["key"], d["org"], d["path"], d["file"], d["visibility"], tuple(d["departments"])) for d in rows]


def all_pdf_sources():
    """PDF 키 -> 쪽 목록(쪽마다 문단 목록). 핵심 문서의 원문(pdf_sources.py)과 방해 문서의 생성 결과를 합친다."""
    from evaluation.corpus import distractors
    from evaluation.corpus.pdf_sources import PDF_SOURCES

    sources = dict(PDF_SOURCES)
    for entry in distractors.plan():
        if entry["file"].endswith(".pdf"):
            sources[entry["key"]] = distractors.render(entry)
    return sources


def pdf_pages(key):
    return all_pdf_sources()[key]


def core_keys():
    """손으로 쓴 핵심 문서의 키(평가셋의 모든 정답과 권한 밖 문서가 여기 있다). 방해 문서를 뺀 가벼운 세계가 필요한 시험이 쓴다."""
    return {d["key"] for d in _manifest()["documents"]}


def by_key():
    return {document.key: document for document in documents()}


def visible_keys(org, departments):
    """org 조직의 구성원이고 departments 부서에 속한 사용자가 열람할 수 있어야 하는 문서 키 집합(목록만으로 계산한 기대값)."""
    mine = set(departments)
    return {
        d.key for d in documents() if d.org == org and (d.visibility == "ORG" or (d.visibility == "DEPARTMENTS" and mine & set(d.departments)))
    }


def parse(document):
    """실제 형식 파서로 읽은 블록 목록(파싱 자식 프로세스 없이 같은 코드 경로를 쓴다)."""
    return registry.format_module(document.format).parse(str(document.path_on_disk))
