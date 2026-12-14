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
from dataclasses import dataclass, field
from uuid import UUID

CHECK_FAILED = "CITATION_CHECK_FAILED"
NO_VERIFIED_CITATION = "NO_VERIFIED_CITATION"

# 글자(낱말 문자)가 하나도 없고, 번호 목록 표식("1.", "2)")만 허용한다. 숫자 한 글자("1")나 "100원"은 연결 문구가 아니다.
_CONNECTOR = re.compile(r"(?:[\s\W_]|\d{1,2}[.)])*")

# 연결 글 허용 조건(이슈 42). 공백을 뺀 글자 수 상한, 숫자 금지, 부정·예외 표지 금지. 표지는 짧아도 뜻을 바꾸므로(예: "지 않습니다.") 하나라도 있으면 주장으로 본다.
GLUE_MAX_CHARS = 12
_DIGIT = re.compile(r"\d")
# 한글 숫자 금액(삼만 원, 오천 명 ...)도 숫자다. 아라비아 숫자가 없어도 연결 글이 아니다(짧은 주장이 연결 글로 새지 않게 한다).
_KOREAN_AMOUNT = re.compile(r"[일이삼사오육칠팔구십백천만억조]{2,}\s*(?:원|명|개|건|회|일|년|개월|시간|분|배|퍼센트)")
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


# 인용 문단에서 글자 그대로 옮긴 같은 문장 조각(이슈 49). 사용자는 인용 없는 조각 때문의 실패를 고치라고 결정했다(2026-12-14). 글자 그대로 옮긴 글로 한정하는 설계는 메인 세션이 두 차례 리뷰 뒤에 골랐다.
# 인용 없는 조각이 같은 문장 안에서 인용 조각 바로 옆에 있고 그 인용 조각의 인용 문단(문단 하나씩 따로) 안에 글자 그대로 있으면 주장이 아니다.
# 낱말 유사도(2-gram)·숫자·부정 표지 대조는 정직한 바꿔 쓰기와 뜻을 뒤집은 글을 가르지 못해 두지 않는다.
# 보증은 출처 연결이다: 그 말이 독자가 열어 볼 수 있는 인용 문단 안에 있다. 문단 뜻과 같다는 것까지는 보지 않는다(인용 블록의 글과 인용 문단의 대조도 지금 없다).
# `support_report`의 규칙:
#   1. 조각과 문단을 NFC(정준 정규화만)로 바꾼다. 호환 정규화(NFKC)는 쓰지 않는다: 위첨자·전각·분수 글자가 화면에서는 다른데 같은 글로 접히기 때문이다.
#   2. 조각 앞의 "네," "예,"만 뗀다(다른 머리는 떼지 않는다). 양 끝의 공백과 쉼표를 벗기고, 남은 글이 없으면 받지 않는다.
#   3. 조각의 공백 토큰이 문단 하나의 연속한 토큰 열과 같아야 한다(문단을 이어 붙이지 않는다). 기호까지 모든 글자를 비교하고, 다음 차이만 무시한다:
#      열 첫 문단 토큰 앞의 여는 괄호·따옴표, 열 마지막 문단 토큰 뒤의 구두점·닫는 괄호·따옴표(문단 쪽만, 조각 쪽은 쉼표와 공백뿐). 토큰 안에서 시작하거나 끝나는 일치는 일치가 아니다.
#   4. 열 바로 앞 문단 토큰이나, 열이 든 문장(앞 문장 끝 표시나 줄바꿈 뒤부터)에서 열 앞에 있는 문단 토큰이 부정어이면 받지 않는다. 부정어는 글자만 남겨(기호·강조 표시·서식 문자 제외) 대소문자를 무시하고 견준다.
_ANSWER_HEAD = re.compile(r"^\s*(?:네|예)\s*,\s*")
_EDGE = " \t\r\n,"
_OPENERS = "([{\"'“‘「『"
_TRAILERS = ".,;:!?)]}\"'”’」』"
_NEGATORS = frozenset(
    {"안", "못", "no", "not", "never", "non", "without", "except", "cannot", "nor", "neither", "nobody", "nothing", "none", "unless", "hardly", "rarely", "seldom", "barely"}
)
_SENTENCE_END = (".", "?", "!", "。", "．", "？", "！", "…", "\n", "\r")
_CLOSERS = " \t)]}\"'”’」』»›》〉"  # 문장 끝 뒤에 붙는 닫는 표시. 끝을 볼 때 걷어 낸다
_EMPHASIS = "*_~`"  # 마크다운 강조 표시. 끝·앞을 볼 때 걷어 낸다
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "`": "'"})

CONNECTOR, GLUE, SUPPORTED, CLAIM = "connector", "glue", "supported", "claim"


def _nfc(text):
    return unicodedata.normalize("NFC", text)


def _is_format(char):
    return unicodedata.category(char) == "Cf"  # 폭 없는 공백, 방향 표시 같은 서식 문자


def ends_sentence(text):
    """끝(뒤쪽 공백, 닫는 따옴표·괄호, 마크다운 강조 표시, 서식 문자는 뺀다)이 `.` `?` `!` `。` `…` 또는 줄바꿈이면 문장이 거기서 끝난다."""
    text = _nfc(text)
    end = len(text)
    while end and (text[end - 1] in _CLOSERS or text[end - 1] in _EMPHASIS or _is_format(text[end - 1])):
        end -= 1
    return text[:end].endswith(_SENTENCE_END)


def starts_with_sentence_break(text):
    """앞(공백, 마크다운 강조 표시, 서식 문자 제외)이 문장 끝 표시나 줄바꿈이면 이 글은 앞 문장을 끝내는 글자로 시작한다."""
    text = _nfc(text)
    start = 0
    while start < len(text) and (text[start] in " \t" or text[start] in _EMPHASIS or _is_format(text[start])):
        start += 1
    return text[start:].startswith(_SENTENCE_END)


def _is_negator(token):
    """토큰이 부정어인가: 글자만 남기고(기호·강조·서식 문자 제외) 대소문자를 무시해 목록과 견주고, `n't` 꼴은 가장자리 기호만 벗기고 본다."""
    cleaned = "".join(char for char in token.translate(_APOSTROPHES) if not _is_format(char)).casefold()
    if "".join(char for char in cleaned if unicodedata.category(char).startswith("L")) in _NEGATORS:
        return True
    return cleaned.strip("".join(char for char in set(cleaned) if not char.isalpha())).endswith("n't")


def _tokens(text):
    """(공백 토큰 목록, 토큰마다 새 줄에서 시작하는지). 줄바꿈도 문장 경계라 간격을 같이 본다."""
    tokens, new_line, last_end = [], [], 0
    for match in re.finditer(r"\S+", text):
        tokens.append(match.group())
        new_line.append("\n" in text[last_end : match.start()] or "\r" in text[last_end : match.start()])
        last_end = match.end()
    return tokens, new_line


def _first_forms(token, single):
    forms = {token, token.lstrip(_OPENERS)}
    if single:
        forms |= {form.rstrip(_TRAILERS) for form in forms}
    return forms


def _last_forms(token):
    return {token, token.rstrip(_TRAILERS)}


def _negator_before(tokens, new_line, start):
    """열 앞 토큰 중 부정어가 있는가: 바로 앞 토큰과, 열이 든 문장의 시작부터 열 앞까지의 토큰."""
    if not start:
        return False
    sentence = start
    while sentence > 0 and not new_line[sentence] and not ends_sentence(tokens[sentence - 1]):
        sentence -= 1
    return any(_is_negator(token) for token in {*tokens[sentence:start], tokens[start - 1]})


def _contains_run(wanted, paragraph):
    tokens, new_line = _tokens(paragraph)
    size = len(wanted)
    if size > len(tokens):
        return False
    index = {}
    for position, token in enumerate(tokens[: len(tokens) - size + 1]):
        for form in _first_forms(token, size == 1):
            index.setdefault(form, []).append(position)
    middle = wanted[1:-1]
    for start in index.get(wanted[0], ()):
        if size > 1 and (tokens[start + 1 : start + size - 1] != middle or wanted[-1] not in _last_forms(tokens[start + size - 1])):
            continue
        if _negator_before(tokens, new_line, start):
            continue
        return True
    return False


@dataclass(frozen=True)
class SupportReport:
    """조각 하나를 인용 문단에 견준 결과. `head`는 뗀 "네,"·"예,"(없으면 빈 문자열), `paragraph`는 글자 그대로 들어 있던 문단과 그 번호(`paragraph_index`, 후보 목록 안 위치).
    `reason`은 받지 못한 이유다: `empty`(남는 글이 없다), `not_verbatim`(어느 문단에도 글자 그대로 없거나 부정어가 앞에 있다)."""

    ok: bool
    reason: str = ""
    head: str = ""
    paragraph: str = ""
    paragraph_index: int = -1


def support_report(text, paragraphs):
    """`paragraphs`는 인용 문단의 글 목록이다(문단마다 따로 후보다)."""
    text = _nfc(text)
    match = _ANSWER_HEAD.match(text)
    head = match.group().strip() if match else ""
    wanted = text[match.end() :].strip(_EDGE).split() if match else text.strip(_EDGE).split()
    if not wanted:
        return SupportReport(False, "empty", head)
    for index, paragraph in enumerate(paragraphs):
        if _contains_run(wanted, _nfc(paragraph)):
            return SupportReport(True, "", head, paragraph, index)
    return SupportReport(False, "not_verbatim", head)


def is_supported_clause(text, paragraphs):
    return support_report(text, paragraphs).ok


@dataclass(frozen=True)
class Judgement:
    """인용 없는 조각 하나의 판정. `support`와 `report`는 받아들인 조각(SUPPORTED)에만 있고 `support`는 글자 그대로 들어 있던 문단이다."""

    kind: str
    support: str = ""
    report: SupportReport | None = None


def judge_uncited(parts, resolve):
    """부분마다 인용 없는 조각이면 `Judgement`, 인용이 있으면 None. 인용이 하나라도 안 맞는 조각은 옆 조각을 뒷받침하지 못한다.
    옆은 바로 앞뒤 조각뿐이다(사이에 연결 글이 끼면 붙어 있지 않다). 뒤 조각이 인용이고 이 조각이 문장을 끝내지 않으면 앞쪽 조건절, 앞 조각이 인용이고 그 글이 문장을 끝내지 않으며 이 조각이 문장 끝 표시로 시작하지 않으면 뒤쪽 조각이다.
    두 쪽이 다 해당하면 어느 한쪽 문단 안에 글자 그대로 있으면 받는다. 지원 글은 옆 인용 조각의 모든 인용의 문단 목록이다."""
    supports = []
    for part in parts:
        found = [resolve(citation) for citation in part.citations]
        supports.append([paragraph for item in found for paragraph in item[1]] if part.citations and all(found) else None)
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
    for paragraphs in sides:
        report = support_report(text, paragraphs)
        if report.ok:
            return Judgement(SUPPORTED, report.paragraph, report)
    return Judgement(CLAIM)


def _verified_chunk(citation, sent):
    """인용이 맞으면 (그 청크의 ID, 인용한 문단 범위의 문단 글 목록), 아니면 None. 글은 모델이 준 `cited_text`가 아니라 보낸 문단(`sent`)에서 읽는다."""
    index = citation.search_result_index
    if not 0 <= index < len(sent):
        return None
    chunk = sent[index]
    if citation.source != f"kh:chunk:{chunk.chunk_id}":
        return None
    if not 0 <= citation.start_block_index < citation.end_block_index <= len(chunk.paragraphs):
        return None
    paragraphs = chunk.paragraphs[citation.start_block_index : citation.end_block_index]
    if _squash(citation.cited_text) != _squash("".join(paragraphs)):
        return None
    return chunk.chunk_id, list(paragraphs)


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
