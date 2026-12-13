"""임베딩 실패. 색인 중이면 작업 실패 EMBEDDING_FAILED(재시도 가능)다(시스템 아키텍처 7절). 질의 중이면 호출하는 쪽이 503 SEARCH_UNAVAILABLE로 바꾼다(이슈 7)."""

from library.formats.errors import JobFailure


class EmbeddingFailed(JobFailure):
    """공급자 오류, 시간 초과, 잘못된 응답. 메시지에는 키와 본문 글을 싣지 않는다."""

    code = "EMBEDDING_FAILED"
    next_action = "RETRY"
    # 공급자가 HTTP 상태로 거절했을 때만 채운다. 운영 문구(str)에는 싣지 않고 녹화 명령이 읽는다(이슈 18: 429가 어떤 상한인지 사용자에게 보인다).
    status_code = None
    provider_detail = None
