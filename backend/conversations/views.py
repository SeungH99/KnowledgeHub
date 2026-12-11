"""대화 API(API 명세서 4.1절): 목록(커서), 열기(다시 열 때 재판정), 삭제.

조회는 모두 주체 `(org, user, visit)` 범위 매니저를 거친다. 남의 대화, 다른 조직의 대화, 다른 시연 방문 세션의 대화, 없는 대화, 형식이 틀린
ID는 모두 같은 404다. `DEMO`인데 세션에 유효한 방문 세션이 없으면 401이다(Outside #3). 삭제는 멱등 키를 쓰지 않는다(API 명세서 1절).
"""

from django.db import transaction
from rest_framework.exceptions import NotAuthenticated, NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from config.query_params import parse_uuid
from config.timeformat import iso
from conversations.cursor import ConversationCursorPagination
from conversations.models import Conversation
from conversations.reopen import open_conversation
from conversations.subject import Subject
from organizations.access import ANY_ROLE, OrganizationScopedMixin
from organizations.models import DemoVisit, Role


class ConversationApiView(OrganizationScopedMixin, APIView):
    allowed_roles = ANY_ROLE

    def subject(self, request):
        """요청의 주체. 체험 계정은 서버 세션의 방문 세션(이 조직·이 사용자의 것)이 있어야 하고 없으면 401이다."""
        visit_id = None
        if self.membership.role == Role.DEMO:
            visit_id = parse_uuid(str(request.session.get("demo_visit_id", "")))
            owned = visit_id is not None and DemoVisit.objects.filter(
                id=visit_id, org_id=self.organization_id, user_id=request.user.id
            ).exists()
            if not owned:
                raise NotAuthenticated()
        return Subject(org_id=self.organization_id, user_id=request.user.id, visit_id=visit_id)


class ConversationCollection(ConversationApiView):
    def get(self, request, org_id):
        subject = self.subject(request)
        paginator = ConversationCursorPagination()
        page = paginator.paginate_queryset(Conversation.objects.for_subject(subject), request, view=self)
        return paginator.get_paginated_response(
            [{"id": str(row.id), "title": row.title, "updated_at": iso(row.updated_at)} for row in page]
        )


class ConversationDetail(ConversationApiView):
    @staticmethod
    def path_conversation_id(raw):
        conversation_id = parse_uuid(raw)
        if conversation_id is None:
            raise NotFound()
        return conversation_id

    def get(self, request, org_id, conversation_id):
        conversation_id = self.path_conversation_id(conversation_id)
        body = open_conversation(self.subject(request), conversation_id)
        if body is None:
            raise NotFound()
        return Response(body)

    def delete(self, request, org_id, conversation_id):
        conversation_id = self.path_conversation_id(conversation_id)
        subject = self.subject(request)
        with transaction.atomic():
            # 응답 커밋과 같은 행을 잠그고 지운다(D10). 턴과 질문별 범위는 DB의 연쇄 삭제가 지운다.
            locked = Conversation.objects.for_subject(subject).select_for_update().filter(pk=conversation_id).first()
            if locked is None:
                raise NotFound()
            locked.delete()
        return Response(status=204)
