"""대화 목록의 커서 페이지네이션(API 명세서 1절: 대화 목록만 커서 방식이다).

새 대화가 맨 위에 붙어 쪽 번호로는 중복·누락이 생기므로 정렬 키 `(updated_at DESC, id DESC)`의 마지막 값을 커서로 쓴다(키셋).
커서는 불투명 문자열이고 정렬 키만 담는다. 목록 queryset이 이미 주체 범위로 좁혀져 있어 커서를 바꿔도 남의 대화에는 닿지 않는다.
`page_size`는 쪽 번호 방식과 같은 값(기본 50, 최대 100)이다. 응답은 `results`와 `next`(다음 커서 또는 null)다.
"""

import base64
import binascii
import json
import uuid
from datetime import datetime

from django.db.models import Q
from rest_framework.response import Response

from config.api_exceptions import InvalidInput
from config.pagination import PagePagination
from config.timeformat import iso


class ConversationCursorPagination(PagePagination):
    cursor_query_param = "cursor"

    def paginate_queryset(self, queryset, request, view=None):
        params = request.query_params
        size = self.page_size
        raw_size = params.get(self.page_size_query_param)
        if raw_size is not None:
            size = self._read_positive_int(raw_size, self.max_page_size)
            if size is None:
                raise InvalidInput(
                    [
                        {
                            "field": f"/{self.page_size_query_param}",
                            "message": f"1 이상 {self.max_page_size} 이하의 정수를 입력하세요.",
                        }
                    ]
                )
        queryset = queryset.order_by("-updated_at", "-id")
        raw_cursor = params.get(self.cursor_query_param)
        if raw_cursor is not None:
            updated_at, last_id = self.decode(raw_cursor)
            queryset = queryset.filter(Q(updated_at__lt=updated_at) | Q(updated_at=updated_at, id__lt=last_id))
        rows = list(queryset[: size + 1])
        self.has_next = len(rows) > size
        self.page = rows[:size]
        self.next_cursor = self.encode(self.page[-1]) if self.has_next else None
        return self.page

    def get_paginated_response(self, data):
        return Response({"results": data, "next": self.next_cursor})

    @staticmethod
    def encode(row):
        raw = json.dumps([iso(row.updated_at), str(row.id)]).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def decode(self, text):
        try:
            padded = text + "=" * (-len(text) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
            if not isinstance(payload, list) or len(payload) != 2 or not all(isinstance(item, str) for item in payload):
                raise ValueError("커서는 [시각, ID] 문자열 둘이어야 합니다.")
            updated_at = datetime.fromisoformat(payload[0].replace("Z", "+00:00"))
            if updated_at.tzinfo is None:
                raise ValueError("커서 시각에는 시간대가 있어야 합니다.")
            return updated_at, uuid.UUID(payload[1])
        except (ValueError, TypeError, binascii.Error, UnicodeDecodeError):
            raise InvalidInput([{"field": f"/{self.cursor_query_param}", "message": "올바른 커서가 아닙니다."}]) from None
