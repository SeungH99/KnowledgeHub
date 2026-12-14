"""근거 충분성 판정(OPEN-15, 생성 전 관문). 이슈 42(2026-12-14)에서 키워드 적중 규칙을 없앴다.

규칙: 허용된 이전 청크가 하나라도 있으면 근거 있음(PRIOR_CHUNKS). 이전 청크가 없고 후보도 없으면 보류(NO_CANDIDATES). 후보가 있으면 최상위 벡터 유사도가
τ 이상일 때만 근거 있음(ABOVE_TAU), 아니면 보류(BELOW_TAU)다. 키워드 적중은 순위(RRF)에만 쓰고 판정에는 쓰지 않는다. 단계 B 실측에서 키워드 갈래가 거의 늘 적중해
보류 대상 10건 중 0건을 막았기 때문이다. RRF 점수도 쓰지 않는다.
τ는 임베딩 모델마다 다른 값이다(`config.limits.EVIDENCE_TAU`는 녹화에 쓴 voyage-4 기준). 보정하지 않은 가짜 임베더(`fake-hash-1024`)에는 값이 없어
(`evidence_tau_for_model`이 None) 후보가 있으면 통과시킨다. 그래서 가짜 백엔드 스택과 시험이 전부 보류되지 않는다. 진짜 모델에는 늘 τ가 있다.
"""

from dataclasses import dataclass

from django.conf import settings

from config import limits
from library.embeddings.fake import MODEL_KEY as FAKE_MODEL_KEY


@dataclass(frozen=True)
class Verdict:
    sufficient: bool
    reason: str


def evidence_tau_for_model(model_key):
    """모델이 보정된 τ를 가졌으면 그 값, 가짜 임베더처럼 보정하지 않은 모델이면 None."""
    return None if model_key == FAKE_MODEL_KEY else limits.EVIDENCE_TAU


def judge(result, *, prior_allowed=0, tau=None):
    """result는 `candidates()`의 SearchResult. prior_allowed는 허용된 이전 턴 청크 수. tau가 None이면 설정 EVIDENCE_TAU를 쓴다."""
    if prior_allowed > 0:
        return Verdict(True, "PRIOR_CHUNKS")
    if not result.candidates:
        return Verdict(False, "NO_CANDIDATES")
    tau = settings.EVIDENCE_TAU if tau is None else tau
    if tau is None:
        return Verdict(True, "TAU_UNDECIDED")
    if result.top_similarity is not None and result.top_similarity >= tau:
        return Verdict(True, "ABOVE_TAU")
    return Verdict(False, "BELOW_TAU")
