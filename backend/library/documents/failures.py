"""색인 작업 실패 코드 표(API 명세서 3절 "작업 실패 코드 후보", 9절 새 코드 6개). HTTP 오류가 아니라 작업 행(`IndexJob.failure_code`)과
문서 상세·작업 상세의 `failure`에 실리는 값이다. 워커(이슈 6)는 이 표의 코드만 쓴다.

`next_action`: REPLACE_FILE(원본을 바꿔야 한다), RETRY(같은 파일로 다시 시도하면 된다), CONTACT_OPERATOR(운영자 확인). 정제된 공개 문구만 둔다.
입력 자체 실패(next_action이 REPLACE_FILE)는 재시도해도 같은 결과라서 재시도를 거절한다(JOB_NOT_RETRYABLE, library/documents/services.py의 retry_job).
"""

REPLACE_FILE = "REPLACE_FILE"
RETRY = "RETRY"
CONTACT_OPERATOR = "CONTACT_OPERATOR"

# code: (공개 문구, next_action)
JOB_FAILURES = {
    "PDF_ENCRYPTED": ("암호가 걸린 PDF라 내용을 읽을 수 없습니다.", REPLACE_FILE),
    "PDF_CORRUPTED": ("PDF 파일이 손상되어 읽을 수 없습니다.", REPLACE_FILE),
    "PDF_NO_TEXT": ("텍스트가 없는 PDF(스캔본)입니다.", REPLACE_FILE),
    "PDF_PAGE_LIMIT": ("페이지 수가 설정된 한도를 넘었습니다.", REPLACE_FILE),
    "PARSE_TIMEOUT": ("파일을 읽는 데 걸린 시간이 한도를 넘었습니다.", RETRY),
    "LIMIT_EXCEEDED": ("파일의 구조(장·행 수 등)가 설정된 한도를 넘었습니다.", REPLACE_FILE),
    "ARCHIVE_TOO_LARGE": ("압축을 풀었을 때의 크기가 한도를 넘었습니다.", REPLACE_FILE),
    "LOCATOR_MISMATCH": ("문서 위치 정보가 맞지 않아 색인하지 못했습니다.", CONTACT_OPERATOR),
    "PARSE_RESOURCE_LIMIT": ("파일을 읽는 데 필요한 메모리가 한도를 넘었습니다.", REPLACE_FILE),
    "EMBEDDING_FAILED": ("검색용 벡터를 만들지 못했습니다.", RETRY),
    "STALE_TARGET": ("더 새로운 작업이 접수되어 이 작업은 반영되지 않았습니다.", RETRY),
    "DOCUMENT_DELETED": ("문서가 지워져 작업을 끝내지 못했습니다.", CONTACT_OPERATOR),
    "WORKER_LOST": ("처리가 반복해서 중단되어 작업을 닫았습니다.", CONTACT_OPERATOR),
    "INTERNAL_ERROR": ("처리 중 문제가 발생했습니다.", RETRY),
}


def failure_info(code):
    """(공개 문구, next_action). 표에 없는 코드는 일반 문구와 운영자 확인이다."""
    return JOB_FAILURES.get(code, ("처리 중 문제가 발생했습니다.", CONTACT_OPERATOR))


def failure_body(job):
    """작업의 실패 사유(`failure`). 실패가 아니면 None이다. 작업에 문구·next_action이 있으면 그것을, 없으면 표의 값을 쓴다."""
    if job.status != "FAILED":
        return None
    message, next_action = failure_info(job.failure_code)
    return {
        "code": job.failure_code,
        "message": job.failure_message or message,
        "next_action": job.next_action or next_action,
    }
