"""RFC 9457 문제 응답(API 명세서 9절). SmartFlow ERP의 config/problems.py를 복사해 KH 계약으로 고쳤다(D1-AUTH).

ERP와 다른 점: type 접두가 urn:knowledgehub:problem:, 세션 없음(AUTH_REQUIRED)이 401이고, 재고·주문 코드는 없다.
코드는 이슈마다 필요한 만큼만 더한다(API 명세서 9절 표).
"""

from django.http import JsonResponse

PROBLEMS = {
    "INVALID_INPUT": (
        400,
        "입력값을 확인하세요",
        "요청 형식이나 필수 입력값이 올바르지 않습니다.",
        "표시된 입력값을 수정해 다시 시도하세요.",
    ),
    "AUTH_REQUIRED": (
        401,
        "로그인이 필요합니다",
        "로그인 정보 또는 현재 세션을 확인할 수 없습니다.",
        "로그인 정보를 확인해 다시 로그인하세요.",
    ),
    "CSRF_FAILED": (
        403,
        "요청을 확인할 수 없습니다",
        "요청을 검증하는 CSRF 정보가 유효하지 않습니다.",
        "현재 세션의 CSRF 정보를 다시 받은 뒤 요청을 확인하세요.",
    ),
    "ROLE_REQUIRED": (
        403,
        "요청 권한이 없습니다",
        "현재 역할로 이 요청을 수행할 수 없습니다.",
        "접근할 수 있는 화면으로 돌아가세요.",
    ),
    "SCOPE_NOT_ALLOWED": (
        403,
        "선택할 수 없는 열람 범위입니다",
        "관리 범위 밖의 열람 범위를 골랐습니다.",
        "자기 관리 범위 안의 열람 범위를 고르세요.",
    ),
    "NOT_FOUND": (
        404,
        "대상을 찾을 수 없습니다",
        "요청한 대상을 찾을 수 없습니다.",
        "접근할 수 있는 화면에서 다시 시작하세요.",
    ),
    "METHOD_NOT_ALLOWED": (
        405,
        "지원하지 않는 요청 방식입니다",
        "이 경로에서는 해당 HTTP 메서드를 지원하지 않습니다.",
        "요청 경로와 메서드를 확인하세요.",
    ),
    "NOT_ACCEPTABLE": (
        406,
        "지원하지 않는 응답 형식입니다",
        "이 경로는 JSON 응답을 제공합니다.",
        "요청의 Accept 헤더를 확인하세요.",
    ),
    "UNSUPPORTED_MEDIA_TYPE": (
        415,
        "지원하지 않는 요청 형식입니다",
        "이 경로는 JSON 본문을 받습니다.",
        "요청 본문과 Content-Type 헤더를 확인하세요.",
    ),
    "IDEMPOTENCY_KEY_CONFLICT": (
        409,
        "요청 키를 다시 확인하세요",
        "같은 요청 키로 내용이 다른 요청이 이미 접수되었습니다.",
        "기존 요청과 키를 확인하고, 새로운 의도인 경우에만 새 키로 다시 요청하세요.",
    ),
    "FOLDER_NAME_CONFLICT": (
        409,
        "같은 이름의 폴더가 있습니다",
        "같은 위치에 같은 이름의 폴더가 이미 있습니다.",
        "다른 이름을 입력하세요.",
    ),
    "FOLDER_NOT_EMPTY": (
        409,
        "비어 있지 않은 폴더입니다",
        "하위 폴더나 문서가 남아 있어 지울 수 없습니다.",
        "하위 폴더와 문서를 옮기거나 지운 뒤 다시 시도하세요.",
    ),
    "FILE_UNSUPPORTED_TYPE": (
        415,
        "지원하지 않는 파일 형식입니다",
        "파일 확장자와 내용(매직 바이트)이 등록된 형식과 맞지 않습니다.",
        "지원하는 형식의 파일로 바꿔 다시 올리세요.",
    ),
    "PDF_UNSUPPORTED_TYPE": (
        415,
        "PDF 파일이 아닙니다",
        "파일 내용이 PDF 시그니처로 시작하지 않습니다.",
        "PDF 파일로 바꿔 다시 올리세요.",
    ),
    "LIMIT_EXCEEDED": (
        413,
        "한도를 넘었습니다",
        "한 번에 올릴 수 있는 파일 수나 전체 크기를 넘었습니다.",
        "파일 수나 크기를 줄여 나누어 올리세요.",
    ),
    # 문구와 필드: ERP 저장소의 게이트웨이가 413 응답에 옮겨 쓴다. 바꾸면 계약 시험(tests/test_edge_contract.py)과 그쪽을 함께 바꾼다.
    "FILE_TOO_LARGE": (
        413,
        "파일이 너무 큽니다",
        "파일 하나의 크기가 이 형식의 상한을 넘었습니다.",
        "파일을 줄이거나 나누어 다시 올리세요.",
    ),
    "PDF_TOO_LARGE": (
        413,
        "PDF 파일이 너무 큽니다",
        "PDF 파일의 크기가 상한(25 MiB)을 넘었습니다.",
        "파일을 줄이거나 나누어 다시 올리세요.",
    ),
    "PDF_ENCRYPTED": (
        422,
        "암호가 걸린 PDF입니다",
        "암호가 걸려 있어 내용을 읽을 수 없습니다.",
        "암호를 푼 파일로 바꿔 다시 올리세요.",
    ),
    "FORMAT_MISMATCH": (
        422,
        "문서와 다른 형식의 파일입니다",
        "올린 파일의 형식이 이 문서의 형식과 다릅니다.",
        "같은 형식의 파일을 올리거나, 새 문서로 올리세요.",
    ),
    "DOCUMENT_STATE_CONFLICT": (
        409,
        "문서 상태가 맞지 않습니다",
        "문서의 현재 상태에서는 이 요청을 처리할 수 없습니다.",
        "문서의 최신 상태를 확인한 뒤 다시 시도하세요.",
    ),
    "VERSION_CONFLICT": (
        409,
        "다른 버전이 먼저 저장되었습니다",
        "편집을 시작한 뒤 이 문서의 최신 버전이 바뀌었거나, 이 임시 저장은 더 이상 현재 임시 저장이 아닙니다.",
        "내 내용을 충돌 사본으로 보존하고 최신 버전을 여세요.",
    ),
    "EDIT_LEASE_LOST": (
        409,
        "편집 잠금이 풀렸습니다",
        "다른 사람이 편집 중이거나 편집 잠금이 만료되어 이 편집 세션은 쓸 수 없습니다. 임시 저장은 남아 있습니다.",
        "읽기 전용으로 열고, 편집이 끝나면 다시 편집을 시작하세요.",
    ),
    "EDITOR_SCHEMA_VIOLATION": (
        422,
        "편집기 내용을 저장할 수 없습니다",
        "편집기 내용이 이 형식의 저장 규칙을 벗어났습니다.",
        "내용을 확인해 다시 저장하고, 같은 문제가 계속되면 운영자에게 문의하세요.",
    ),
    "JOB_NOT_RETRYABLE": (
        409,
        "다시 시도할 수 없는 작업입니다",
        "이 작업은 현재 목표가 아니거나 다시 시도해도 같은 결과입니다.",
        "문서의 최신 작업을 확인하거나 파일을 교체하세요.",
    ),
    # 문구와 필드: ERP 저장소의 게이트웨이가 429 응답에 옮겨 쓴다. 바꾸면 계약 시험(tests/test_edge_contract.py)과 그쪽을 함께 바꾼다.
    "RATE_LIMITED": (
        429,
        "요청이 너무 많습니다",
        "짧은 시간에 요청이 너무 많아 잠시 제한했습니다.",
        "잠시 뒤 다시 시도하세요.",
    ),
    # 매핑하지 않은 APIException용 일반 코드. 상태는 원래 예외의 것을 그대로 쓴다(problem_response의 status).
    "REQUEST_FAILED": (
        400,
        "요청을 처리할 수 없습니다",
        "요청을 처리하지 못했습니다.",
        "요청을 확인한 뒤 다시 시도하세요.",
    ),
    "STORAGE_BUSY": (
        503,
        "데이터베이스를 사용할 수 없습니다",
        "데이터베이스에 연결할 수 없거나 준비되지 않았습니다.",
        "잠시 후 다시 시도하세요.",
    ),
    "SEARCH_UNAVAILABLE": (
        503,
        "검색을 완료하지 못했습니다",
        "질의 임베딩 실패나 시간 초과로 검색을 마치지 못했습니다.",
        "질문은 그대로 두고 잠시 뒤 다시 시도하세요.",
    ),
    "INTERNAL_ERROR": (
        500,
        "요청을 처리할 수 없습니다",
        "처리 중 문제가 발생했습니다.",
        "같은 문제가 계속되면 요청 ID와 함께 문의하세요.",
    ),
}

# 401은 WWW-Authenticate 헤더가 있어야 한다(RFC 9110). 세션 쿠키 방식이라 브라우저 인증 창을 띄우지 않는 이름을 쓴다.
UNAUTHORIZED_CHALLENGE = "Session"


def problem_body(request, code, *, errors=None, extra=None, status=None, recovery=None):
    """RFC 9457 문제 본문(dict)과 상태를 만든다. 멱등 서비스가 업무 409를 저장할 때도 쓴다.

    recovery는 표의 복구 안내를 이 요청에서만 바꿀 때 준다(예: 같은 LIMIT_EXCEEDED라도 편집기 상한은 "내용을 줄여 다시 저장하세요")."""
    default_status, title, detail, default_recovery = PROBLEMS[code]
    recovery = recovery or default_recovery
    status = status or default_status
    body = {
        "type": "urn:knowledgehub:problem:" + code.lower().replace("_", "-"),
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
        "request_id": request.request_id,
        "recovery": recovery,
    }
    if errors:
        body["errors"] = errors
    if extra:
        reserved = body.keys() | {"errors"}
        clash = reserved & extra.keys()
        if clash:
            raise ValueError(f"extra는 기본 필드를 덮어쓸 수 없습니다: {sorted(clash)}")
        body.update(extra)
    return status, body


def problem_response(request, code, *, errors=None, extra=None, headers=None, status=None, recovery=None):
    """RFC 9457 문제 응답을 만든다.

    extra는 코드별 확장 필드(next_action 등)다. 기본 필드와 겹치는 이름은 거부한다.
    status는 표에 정한 상태를 바꿀 때만 준다(REQUEST_FAILED가 원래 예외의 상태를 지킬 때).
    """
    status, body = problem_body(request, code, errors=errors, extra=extra, status=status, recovery=recovery)
    headers = dict(headers or {})
    if status == 401:
        headers["WWW-Authenticate"] = UNAUTHORIZED_CHALLENGE
    return JsonResponse(body, status=status, content_type="application/problem+json", headers=headers)


def csrf_failure(request, reason=""):
    return problem_response(request, "CSRF_FAILED")


def bad_request(request, exception=None):
    return problem_response(request, "INVALID_INPUT")


def not_found(request, exception):
    return problem_response(request, "NOT_FOUND")


def server_error(request):
    return problem_response(request, "INTERNAL_ERROR")
