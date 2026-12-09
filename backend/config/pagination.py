"""목록 페이지네이션(API 명세서 1절). 요청은 page(1부터)와 page_size, 응답은 count, next, previous, results다.

ERP는 키셋(cursor) 페이지네이션이지만 KH API 명세서 1절이 쪽 번호 방식을 정하므로 그 계약을 따른다(문서가 이긴다).
next와 previous는 URL이 아니라 쪽 번호(없으면 null)다. Next 프록시 뒤에서는 Host가 kh-backend:8000으로 바뀌어
절대 URL이 브라우저에서 쓸 수 없는 주소가 되기 때문이다.
기본 50, 최대 100(ERP 공통 기반 값. KH에서 확정하지 않았다, confidence: medium). 형식이 틀린 값은 고쳐 쓰지 않고 400이다.
뷰는 정렬이 정해진 queryset을 넘긴다. 건수는 그 queryset(현재 조직과 권한 범위)만 센다.
"""

import re

from django.core.paginator import EmptyPage, Paginator
from rest_framework.pagination import BasePagination
from rest_framework.response import Response

from config.api_exceptions import InvalidInput

_DIGITS = re.compile(r"[0-9]+")
# 이보다 긴 숫자는 int() 변환 전에 거절한다(Python의 정수 문자열 길이 제한에 닿으면 500이 난다).
_MAX_DIGITS = 9


class PagePagination(BasePagination):
    page_size = 50
    max_page_size = 100
    page_query_param = "page"
    page_size_query_param = "page_size"

    def _read_positive_int(self, raw, limit=None):
        if not _DIGITS.fullmatch(raw) or len(raw.lstrip("0")) > _MAX_DIGITS:
            return None
        value = int(raw)
        if value < 1 or (limit is not None and value > limit):
            return None
        return value

    def paginate_queryset(self, queryset, request, view=None):
        params = request.query_params
        errors = []

        size = self.page_size
        raw_size = params.get(self.page_size_query_param)
        if raw_size is not None:
            size = self._read_positive_int(raw_size, self.max_page_size)
            if size is None:
                errors.append(
                    {
                        "field": f"/{self.page_size_query_param}",
                        "message": f"1 이상 {self.max_page_size} 이하의 정수를 입력하세요.",
                    }
                )

        number = 1
        raw_page = params.get(self.page_query_param)
        if raw_page is not None:
            number = self._read_positive_int(raw_page)
            if number is None:
                errors.append({"field": f"/{self.page_query_param}", "message": "1 이상의 정수를 입력하세요."})
        if errors:
            raise InvalidInput(errors)

        paginator = Paginator(queryset, size)
        try:
            self.page = paginator.page(number)
        except EmptyPage:
            raise InvalidInput(
                [{"field": f"/{self.page_query_param}", "message": f"{paginator.num_pages}쪽까지 있습니다."}]
            ) from None
        return list(self.page)

    def get_paginated_response(self, data):
        return Response(
            {
                "count": self.page.paginator.count,
                "next": self.page.next_page_number() if self.page.has_next() else None,
                "previous": self.page.previous_page_number() if self.page.has_previous() else None,
                "results": data,
            }
        )
