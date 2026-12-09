"""세션 인증 API(API 명세서 2절). SmartFlow ERP의 organizations/views.py를 바탕으로 했다(D1-AUTH)."""

from django.contrib import auth
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from config.problems import problem_response
from organizations.models import Membership
from organizations.serializers import LoginSerializer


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


@api_view(["GET"])
def session(request):
    return Response(organization_projection(request.user))


@api_view(["POST"])
def logout(request):
    auth.logout(request)
    return Response(status=204)
