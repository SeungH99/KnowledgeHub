"""색인 작업 실패(HTTP 응답이 아니다). 워커가 이 예외의 code와 next_action을 작업 failure에 적는다(API 명세서 3절 작업 실패 코드)."""


class JobFailure(Exception):
    code = None
    next_action = None


class PdfPageLimitExceeded(JobFailure):
    """PDF 쪽 수가 설정 PDF_MAX_PAGES를 넘었다. 한 쪽도 읽기 전에 낸다."""

    code = "PDF_PAGE_LIMIT"
    next_action = "REPLACE_FILE"
