from rest_framework.authentication import SessionAuthentication as DRFSessionAuthentication
from rest_framework.exceptions import PermissionDenied

from config.api_exceptions import CsrfFailed


class SessionAuthentication(DRFSessionAuthentication):
    """DRF 세션 인증. CSRF 실패를 CSRF_FAILED 문제 응답으로 낸다."""

    def enforce_csrf(self, request):
        try:
            # DRF가 JSON 본문을 해석하기 전에 원본 Django 요청으로 검사한다.
            super().enforce_csrf(request._request)
        except PermissionDenied:
            raise CsrfFailed() from None
