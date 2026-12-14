"""인용 대조(시스템 아키텍처 4.1 ⑧, OPEN-09, API 명세서 4절).

모델 응답의 인용마다 `search_result_index`로 `sent[]`의 청크를 찾고(이전 청크 인용도 같은 방식), `source`가 그 청크의 `kh:chunk:{id}`인지, 문단 범위
`[start, end)`가 청크 안인지, `cited_text`가 그 문단들의 text를 이은 값인지 확인한다. 이어 붙이는 글자는 문서가 밝히지 않아(공백 유무 모두 가능)
공백을 모두 지운 값끼리 비교한다. 인용 없는 text 블록은 세 갈래다(이슈 42, 2026-12-14).
1. 공백·구두점·목록 기호·줄바꿈만이면 연결 문구다. 글을 그대로 보존하려고 `citation_ids`가 빈 블록으로 남긴다(빈 문자열만 뺀다).
2. 공백을 뺀 12자 이하이고 숫자가 없고 부정·예외 표지가 없으면 연결 글로 허용하고 `citation_ids`가 빈 블록으로 남긴다("하고,", "입니다. 다만"을 버리면 문장이 끊긴다).
3. 같은 문장에서 인용 조각 바로 옆에 붙은 조각이 그 인용 문단의 글로 뒷받침되면 받아들이고 역시 `citation_ids`가 빈 블록으로 남긴다(이슈 49, 아래 `is_supported_clause`).
4. 그 밖은 주장이다.
주장이 하나라도 있거나 인용이 하나라도 어긋나면 답 전체가 실패다(문장 단위로 지우지 않는다). 응답 전체에 인용이 하나도 없으면(거절 문장 포함) 인용 대조 실패가
아니라 `NO_VERIFIED_CITATION`(중립 보류)이다. 검증된 인용이 0개여도 같다.
"""

import re
import unicodedata
from dataclasses import dataclass, field, replace
from uuid import UUID

CHECK_FAILED = "CITATION_CHECK_FAILED"
NO_VERIFIED_CITATION = "NO_VERIFIED_CITATION"

# 글자(낱말 문자)가 하나도 없고, 번호 목록 표식("1.", "2)")만 허용한다. 숫자 한 글자("1")나 "100원"은 연결 문구가 아니다.
_CONNECTOR = re.compile(r"(?:[\s\W_]|\d{1,2}[.)])*")

# 연결 글 허용 조건(이슈 42). 공백을 뺀 글자 수 상한, 숫자 금지, 부정·예외 표지 금지. 표지는 짧아도 뜻을 바꾸므로(예: "지 않습니다.") 하나라도 있으면 주장으로 본다.
GLUE_MAX_CHARS = 12
_DIGIT = re.compile(r"\d")
_NEGATION = re.compile(r"않|못|없|아니|아닙|아닌|금지|제외|불가|마세요|(?<![가-힣])안(?![가-힣])|안[되돼됩됐]")


@dataclass(frozen=True)
class SentChunk:
    """모델에 보낸 청크 하나(`sent[]`의 항목). `paragraphs`는 그 청크의 문단(ChunkBlock) 텍스트이고 `search_result`의 content 순서와 같다."""

    chunk_id: UUID
    paragraphs: list


@dataclass(frozen=True)
class Verification:
    ok: bool
    failure: str | None = None
    blocks: list = field(default_factory=list)  # [{"text": ..., "citation_ids": ["c1"]}]
    cited_chunk_ids: list = field(default_factory=list)  # 인용 번호(c1, c2, ...) 순서의 청크 ID


def is_connector(text):
    return _CONNECTOR.fullmatch(text) is not None


def _squash(text):
    return "".join(text.split())


def is_glue(text):
    """인용 없는 짧은 연결 글: 공백 뺀 12자 이하, 숫자(한글 숫자 금액 포함) 없음, 부정·예외 표지 없음."""
    return len(_squash(text)) <= GLUE_MAX_CHARS and not _DIGIT.search(text) and not _NEGATION.search(text) and not _KOREAN_AMOUNT.search(text)


# 인용 문단이 뒷받침하는 같은 문장 조각(이슈 49, 사용자 결정 2026-12-14). 인용 없는 조각이 같은 문장 안에서 인용 조각 바로 옆에 있고 그 인용 문단의 글로 뒷받침되면 주장이 아니다.
# 보증은 출처 연결이다: 그 말이 독자가 열어 볼 수 있는 인용 문단 안에 있다. 문단 뜻과 같다는 것까지는 보지 않는다(인용 블록의 글과 인용 문단의 대조도 지금 없다).
# 조각과 지원 글은 모두 NFKC로 바꾼 뒤 비교한다(전각 숫자·영문). 뒷받침 조건은 전부 만족해야 한다(`support_report`):
#   1. 한글·영문·숫자 글자 수가 SUPPORTED_MAX_CHARS 이하.
#   2. 숫자: 소수는 한 숫자("3.5")이고 천 단위 쉼표는 뺀다. 모든 숫자가 지원 글에 있고, 숫자 바로 뒤의 단위 글자(만, 억, 일, 회, % ...)가 있으면 그 숫자와 단위의 짝도 지원 글에 있다.
#      한글 숫자 금액(삼만 원 등)은 지원 글에 글자 그대로 있다.
#   3. 부정·예외 표지가 조각이나 지원 글 어디에든 있으면 조각이 지원 글에 글자 그대로 들어 있을 때만 받는다(글자는 한글·영문·숫자만 본다).
#   4. 표지가 없으면 모든 글자가 지원 글에 있는 2-gram 하나에는 속해야 하고(문단에 없는 글자 바꿔치기를 막는다), 2-gram의 SUPPORTED_MIN_BIGRAM_COVERAGE 이상이 지원 글에 있어야 한다.
#   5. 위가 안 되면 첫 쉼표에서 나눠, 머리(쉼표 포함)가 연결 글(`is_glue`)이고 나머지가 위 조건을 만족하면 받는다("네, ..."). 머리에 부정 표지가 있으면("아니요, ...") 받지 않는다.
SUPPORTED_MAX_CHARS = 60  # 조각의 한글·영문·숫자 글자 수 상한(잠정). 실제 응답에서 필요한 길이는 이슈 49 재채점 보고에 있다
SUPPORTED_MIN_BIGRAM_COVERAGE = 0.8  # 글자 2-gram 중 인용 문단에 있는 비율의 하한(이상)
_SENTENCE_END = (".", "?", "!", "。", "\n", "\r")
_CLOSERS = " \t)]}\"'”’」』»›》〉"  # 문장 끝 뒤에 붙는 닫는 표시. 끝을 볼 때 걷어 낸다
_CORE_CHARS = re.compile(r"[가-힣A-Za-z0-9]+")
_NUMBER = re.compile(r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?")
_UNIT = re.compile(r"\s*([가-힣A-Za-z%‰])")
_KOREAN_AMOUNT = re.compile(r"[일이삼사오육칠팔구십백천만억조]{2,}\s*(?:원|명|개|건|회|일|년|개월|시간|분|배|퍼센트)")

CONNECTOR, GLUE, SUPPORTED, CLAIM = "connector", "glue", "supported", "claim"


def _nfkc(text):
    return unicodedata.normalize("NFKC", text)


def ends_sentence(text):
    """끝(뒤쪽 공백과 닫는 따옴표·괄호는 뺀다)이 `.` `?` `!` `。` 또는 줄바꿈이면 문장이 거기서 끝난다."""
    return _nfkc(text).rstrip(_CLOSERS).endswith(_SENTENCE_END)


def starts_with_sentence_break(text):
    """앞(공백 제외)이 문장 끝 표시나 줄바꿈이면 이 글은 앞 문장을 끝내는 글자로 시작한다."""
    return _nfkc(text).lstrip(" \t").startswith(_SENTENCE_END)


def _core(text):
    """한글·영문·숫자만 남긴 값(공백과 구두점을 지운다)."""
    return "".join(_CORE_CHARS.findall(text))


def _numbers(text):
    """(숫자, 바로 뒤 단위 글자) 목록. 숫자는 쉼표를 뺀 문자열이고 소수는 한 숫자다. 단위가 없으면 빈 문자열이다."""
    found = []
    for match in _NUMBER.finditer(text):
        unit = _UNIT.match(text, match.end())
        found.append((match.group().replace(",", ""), unit.group(1) if unit else ""))
    return found


def _bigrams(core):
    return [core[index : index + 2] for index in range(len(core) - 1)]


@dataclass(frozen=True)
class SupportReport:
    """조각 하나를 인용 문단 글에 견준 결과. `coverage`는 2-gram 비율이고, 글자 그대로를 요구하는 경우(`negation`)는 들어 있으면 1.0 아니면 0.0이다.
    `negation`은 조각이나 지원 글에 부정·예외 표지가 있다는 뜻이다. `head`는 5번 규칙으로 받았을 때 떼어 낸 연결 글 머리다. `reason`은 받지 못한 이유(받았으면 빈 문자열)."""

    ok: bool
    chars: int
    digits_ok: bool
    negation: bool
    coverage: float
    all_chars_covered: bool = True
    head: str = ""
    reason: str = ""


def _check(text, support):
    core, support_core = _core(text), _core(support)
    supported_numbers = _numbers(support)
    known_numbers = {number for number, _ in supported_numbers}
    known_pairs = set(supported_numbers)
    digits_ok = all(
        number in known_numbers and (not unit or (number, unit) in known_pairs) for number, unit in _numbers(text)
    ) and all(_core(amount) in support_core for amount in _KOREAN_AMOUNT.findall(text))
    negation = _NEGATION.search(text) is not None or _NEGATION.search(support) is not None
    if negation or len(core) < 2:  # 표지가 있으면 글자 그대로 들어 있을 때만. 2-gram을 못 만드는 한두 글자도 같다
        coverage = 1.0 if core and core in support_core else 0.0
        all_covered = coverage == 1.0
    else:
        known = set(_bigrams(support_core))
        hits = [pair in known for pair in _bigrams(core)]
        coverage = sum(hits) / len(hits)
        all_covered = all((hits[i - 1] if i > 0 else False) or (hits[i] if i < len(hits) else False) for i in range(len(core)))
    if not digits_ok:
        reason = "number"
    elif not all_covered:
        reason = "verbatim" if negation else "uncovered_char"
    elif coverage < SUPPORTED_MIN_BIGRAM_COVERAGE - 1e-9:
        reason = "coverage"
    else:
        reason = ""
    return SupportReport(not reason, len(core), digits_ok, negation, coverage, all_covered, "", reason)


def support_report(text, support):
    text, support = _nfkc(text), _nfkc(support)
    chars = len(_core(text))
    if not 0 < chars <= SUPPORTED_MAX_CHARS:
        return SupportReport(False, chars, True, False, 0.0, False, "", "length")
    report = _check(text, support)
    if not report.ok:
        head, comma, rest = text.partition(",")
        if comma and rest.strip() and is_glue(head + comma):
            tail = _check(rest, support)
            if tail.ok:
                return replace(tail, chars=chars, head=head + comma)
    return report


def is_supported_clause(text, support):
    return support_report(text, support).ok


@dataclass(frozen=True)
class Judgement:
    """인용 없는 조각 하나의 판정. `support`와 `report`는 받아들인 조각(SUPPORTED)에만 있다."""

    kind: str
    support: str = ""
    report: SupportReport | None = None


def judge_uncited(parts, resolve):
    """부분마다 인용 없는 조각이면 `Judgement`, 인용이 있으면 None. 인용이 하나라도 안 맞는 조각은 옆 조각을 뒷받침하지 못한다.
    옆은 바로 앞뒤 조각뿐이다(사이에 연결 글이 끼면 붙어 있지 않다). 뒤 조각이 인용이고 이 조각이 문장을 끝내지 않으면 앞쪽 조건절, 앞 조각이 인용이고 그 글이 문장을 끝내지 않으며 이 조각이 문장 끝 표시로 시작하지 않으면 뒤쪽 조각이다.
    두 쪽이 다 해당하면 어느 한쪽 문단의 글로 뒷받침되면 받는다."""
    supports = []
    for part in parts:
        texts = [resolve(citation) for citation in part.citations]
        supports.append("".join(found[1] for found in texts) if part.citations and all(texts) else None)
    judgements = []
    for index, part in enumerate(parts):
        if part.citations:
            judgements.append(None)
        elif is_connector(part.text):
            judgements.append(Judgement(CONNECTOR))
        elif is_glue(part.text):
            judgements.append(Judgement(GLUE))
        else:
            judgements.append(_judge_clause(parts, supports, index))
    return judgements


def _judge_clause(parts, supports, index):
    text = parts[index].text
    sides = []
    if index + 1 < len(parts) and supports[index + 1] is not None and not ends_sentence(text):
        sides.append(supports[index + 1])
    if index > 0 and supports[index - 1] is not None and not ends_sentence(parts[index - 1].text) and not starts_with_sentence_break(text):
        sides.append(supports[index - 1])
    for support in sides:
        report = support_report(text, support)
        if report.ok:
            return Judgement(SUPPORTED, support, report)
    return Judgement(CLAIM)


def _verified_chunk(citation, sent):
    """인용이 맞으면 (그 청크의 ID, 인용한 문단 범위를 이은 글), 아니면 None. 글은 모델이 준 `cited_text`가 아니라 보낸 문단(`sent`)에서 읽는다."""
    index = citation.search_result_index
    if not 0 <= index < len(sent):
        return None
    chunk = sent[index]
    if citation.source != f"kh:chunk:{chunk.chunk_id}":
        return None
    if not 0 <= citation.start_block_index < citation.end_block_index <= len(chunk.paragraphs):
        return None
    joined = "".join(chunk.paragraphs[citation.start_block_index : citation.end_block_index])
    if _squash(citation.cited_text) != _squash(joined):
        return None
    return chunk.chunk_id, joined


def resolver_of(sent):
    return lambda citation: _verified_chunk(citation, sent)


def verify(parts, sent):
    return verify_with(parts, resolver_of(sent))


def verify_with(parts, resolve, *, accept_supported=True):
    """`resolve(citation)`가 (청크 ID, 인용 문단 글) 또는 None을 돌려주는 대조. 운영은 `verify`(보낸 문단 `sent`), 저장된 응답 재채점은 따로 `resolve`를 준다.
    `accept_supported=False`는 이슈 49 이전 규칙(연결 글·짧은 글만 받는다)이다."""
    if not any(part.citations for part in parts):
        return Verification(False, NO_VERIFIED_CITATION)
    judgements = judge_uncited(parts, resolve)
    cited_chunk_ids = []
    blocks = []
    for part, judgement in zip(parts, judgements):
        if judgement is not None:
            if judgement.kind == CONNECTOR:
                # 모델 글을 그대로 보존한다: 화면이 블록을 한 흐름으로 이어 붙이므로 공백·"\n\n"도 제자리에 남긴다(빈 문자열은 보탤 글이 없어 뺀다).
                if part.text:
                    blocks.append({"text": part.text, "citation_ids": []})
                continue
            if judgement.kind == GLUE or (judgement.kind == SUPPORTED and accept_supported):
                blocks.append({"text": part.text, "citation_ids": []})
                continue
            return Verification(False, CHECK_FAILED)
        citation_ids = []
        for citation in part.citations:
            found = resolve(citation)
            if found is None:
                return Verification(False, CHECK_FAILED)
            chunk_id = found[0]
            if chunk_id not in cited_chunk_ids:
                cited_chunk_ids.append(chunk_id)
            citation_id = f"c{cited_chunk_ids.index(chunk_id) + 1}"
            if citation_id not in citation_ids:
                citation_ids.append(citation_id)
        blocks.append({"text": part.text, "citation_ids": citation_ids})
    if not cited_chunk_ids:
        return Verification(False, NO_VERIFIED_CITATION)
    return Verification(True, None, blocks, cited_chunk_ids)
