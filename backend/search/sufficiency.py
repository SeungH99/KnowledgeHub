"""근거 충분성 판정 자리(OPEN-15, 생성 전 관문). 구조만 두고 τ는 이슈 18이 평가셋으로 정한다.

규칙(시스템 아키텍처 10절 OPEN-15): 허용된 이전 청크가 하나라도 있으면 근거 있음. 없으면 새 후보가 있어야 하고, 키워드 적중이 0이며
최상위 벡터 유사도가 τ 미만이면 보류(withheld)다. RRF 점수는 쓰지 않는다. τ가 비어 있는 동안(`settings.EVIDENCE_TAU is None`) 키워드 적중 없이
벡터만 있는 경우는 판정하지 않고 통과시킨다(이슈 18이 값을 채우면 바뀐다).
"""

from dataclasses import dataclass

from django.conf import settings


@dataclass(frozen=True)
class Verdict:
    sufficient: bool
    reason: str


def judge(result, *, prior_allowed=0, tau=None):
    """result는 `candidates()`의 SearchResult. prior_allowed는 허용된 이전 턴 청크 수. tau가 None이면 설정 EVIDENCE_TAU를 쓴다."""
    if prior_allowed > 0:
        return Verdict(True, "PRIOR_CHUNKS")
    if not result.candidates:
        return Verdict(False, "NO_CANDIDATES")
    if result.keyword_hits > 0:
        return Verdict(True, "KEYWORD_HIT")
    tau = settings.EVIDENCE_TAU if tau is None else tau
    if tau is None:
        return Verdict(True, "TAU_UNDECIDED")
    if result.top_similarity is not None and result.top_similarity >= tau:
        return Verdict(True, "ABOVE_TAU")
    return Verdict(False, "BELOW_TAU")
