"""세션 인증 API(API 명세서 2절). SmartFlow ERP의 organizations/views.py를 바탕으로 했다(D1-AUTH)."""

from django.conf import settings
from django.contrib import auth
from django.db import transaction
from django.http import Http404
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.problems import problem_response
from organizations.models import DemoVisit, Membership, Role, User
from organizations.serializers import DemoLoginSerializer, LoginSerializer


def organization_projection(user):
    """로그인과 세션 응답. 유효한(철회되지 않은) 멤버십만 낸다."""
    memberships = (
        Membership.objects.filter(user=user, is_active=True)
        .order_by("org_id")
        .values_list("org_id", "org__name", "role")
    )
    # user_id는 User.id(bigint)를 문자열로 직렬화한다(API 명세서 1절).
    return {
        "user_id": str(user.id),
        "user": {"display_name": user.get_full_name() or user.username},
        "organizations": [{"id": org_id, "name": name, "role": role} for org_id, name, role in memberships],
    }


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def csrf(request):
    return Response({"csrf_token": get_token(request)})


# DRF의 세션 인증은 로그인한 사용자에게만 CSRF를 검사하므로, 로그인 뷰는 Django의 csrf_protect를 직접 건다.
@method_decorator(csrf_protect, name="dispatch")
class Login(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = auth.authenticate(request, **serializer.validated_data)
        if user is None:
            return problem_response(request, "AUTH_REQUIRED")

        organizations = organization_projection(user)
        previous_session_key = request.session.session_key
        auth.login(request, user)
        if previous_session_key and request.session.session_key == previous_session_key:
            request.session.cycle_key()
        return Response(organizations)


# 시연 로그인. 시연 설정이 꺼진 배포에서는 CSRF 검사보다 먼저 404를 내어 이 경로가 있다는 사실도 드러내지 않는다.
@method_decorator(csrf_protect, name="dispatch")
class DemoLogin(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = DemoLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = self.find_demo_user(serializer.validated_data["account"])
        if user is None:
            # 없는 계정, 일반 계정, 철회된 계정이 모두 같은 404다.
            raise Http404

        with transaction.atomic():
            membership = Membership.objects.filter(user=user, is_active=True).order_by("org_id").first()
            visit = DemoVisit.objects.create(org_id=membership.org_id, user=user)
        organizations = organization_projection(user)
        # 인증 백엔드를 거치지 않는 로그인이라 백엔드를 직접 지정한다. 세션 ID와 CSRF 토큰은 login()이 바꾼다.
        auth.login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        request.session["demo_visit_id"] = str(visit.id)
        request.session.set_expiry(settings.DEMO_SESSION_SECONDS)
        return Response(organizations)

    @staticmethod
    def find_demo_user(username):
        """체험 계정은 유효한 멤버십이 모두 DEMO이고 하나 이상 있는 활성 사용자다."""
        user = User.objects.filter(username=username, is_active=True).first()
        if user is None:
            return None
        roles = set(Membership.objects.filter(user=user, is_active=True).values_list("role", flat=True))
        return user if roles == {Role.DEMO} else None


@csrf_exempt
def demo_login(request):
    if not settings.DEMO_LOGIN_ENABLED:
        raise Http404
    return DemoLogin.as_view()(request)


@api_view(["GET"])
def session(request):
    return Response(organization_projection(request.user))


@api_view(["POST"])
def logout(request):
    auth.logout(request)
    return Response(status=204)
