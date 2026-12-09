"""IP당 요청 제한(API 명세서 9절 429 RATE_LIMITED). 한도 값은 settings.THROTTLE_RATES다."""

from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle


class IpRateThrottle(SimpleRateThrottle):
    """scope별로 IP마다 횟수를 센다. IP는 REMOTE_ADDR이고, X-Forwarded-For는 NUM_PROXIES만큼만 믿는다."""

    def get_rate(self):
        return settings.THROTTLE_RATES[self.scope]

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginThrottle(IpRateThrottle):
    scope = "login"


class DemoLoginThrottle(IpRateThrottle):
    scope = "demo_login"
