from uuid import uuid4

from django.core.exceptions import DisallowedHost

from config.problems import bad_request


def api_response_headers(get_response):
    """모든 응답에 X-Request-ID와 Cache-Control: no-store를 붙인다(API 명세서 1절). 허용하지 않는 Host는 400이다."""

    def middleware(request):
        request.request_id = str(uuid4())
        try:
            request.get_host()
        except DisallowedHost:
            response = bad_request(request)
        else:
            response = get_response(request)

        response.headers["X-Request-ID"] = request.request_id
        # 뷰어·원문 응답은 뷰가 no-store, private를 먼저 정한다(API 명세서 1절). 정하지 않은 응답만 no-store다.
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    return middleware
