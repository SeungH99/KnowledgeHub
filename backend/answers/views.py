"""질의 API(API 명세서 4절): `POST queries/`(SSE)와 `GET seed-questions/`.

스트림 전 오류(401, 403, 400, 404, 429)는 problem+json이다. 401·403 판정은 여기서만 한다(시작 뒤 세션이 만료돼도 처리는 끝까지 간다).
스트림 응답은 `text/event-stream`이고 `Cache-Control: no-store`, `X-Accel-Buffering: no`다(edge가 이 경로만 버퍼링을 끈다, 아키텍처 8.1).
"""

from django.http import StreamingHttpResponse
from rest_framework.exceptions import NotFound
from rest_framework.negotiation import BaseContentNegotiation
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle

from answers import inprogress
from answers.models import SeedQuestion
from answers.serializers import QuerySerializer
from answers.service import release_connections, start_query
from answers.stream import acquire_slot, launch, release_slot
from config.api_exceptions import InvalidInput, validation_errors
from conversations.views import ConversationApiView
from organizations.access import ANY_ROLE
from rest_framework.exceptions import ValidationError
from types import SimpleNamespace


class IgnoreClientContentNegotiation(BaseContentNegotiation):
    """브라우저가 `Accept: text/event-stream`을 보내도 406이 나지 않게 한다. 오류 응답은 늘 problem+json이다."""

    def select_parser(self, request, parsers):
        return parsers[0]

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


class QueryCreate(ConversationApiView):
    allowed_roles = ANY_ROLE
    content_negotiation_class = IgnoreClientContentNegotiation

    def post(self, request, org_id):
        subject = self.subject(request)
        serializer = QuerySerializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except ValidationError as error:
            raise InvalidInput(validation_errors(error.detail)) from None
        data = serializer.validated_data
        question = data.get("question")
        if question is None:
            seed = SeedQuestion.objects.filter(org_id=subject.org_id, pk=data["seed_question_id"]).first()
            if seed is None:
                raise NotFound()
            question = seed.text
        conversation_id = data.get("conversation_id")
        conversation = SimpleNamespace(pk=conversation_id) if conversation_id is not None else None

        if not acquire_slot():  # 프로세스당 처리 스레드 상한(OPEN-05). 아무것도 쓰기 전에 거절한다
            inprogress.refuse(inprogress.APP_LIMITED)
        try:
            job = start_query(
                subject,
                question=question,
                conversation=conversation,
                scope_folder_id=data.get("scope_folder_id"),
                client_ip=BaseThrottle().get_ident(request),
                request_id=request.request_id,
            )
            release_connections()  # 스트림 전 요청 스레드의 연결을 반납한다(Outside #2)
            stream = launch(job)
        except BaseException:
            release_slot()
            raise
        response = StreamingHttpResponse(stream, content_type="text/event-stream; charset=utf-8")
        response["Cache-Control"] = "no-store"
        response["X-Accel-Buffering"] = "no"
        return response


class SeedQuestionList(ConversationApiView):
    allowed_roles = ANY_ROLE

    def get(self, request, org_id):
        rows = SeedQuestion.objects.filter(org_id=self.organization_id).order_by("position", "id")
        return Response({"results": [{"id": str(row.id), "text": row.text} for row in rows]})
