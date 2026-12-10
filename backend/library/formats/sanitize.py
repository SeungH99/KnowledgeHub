"""저장 HTML 정화(nh3, 시스템 아키텍처 3.5절, API 명세서 5절 허용 목록, 확장 D32).

허용: 제목, 문단, 목록, 표, 강조, 코드, 줄바꿈, http·https·mailto 링크(새 창, rel="noopener noreferrer"), data-loc 속성.
뺀다: 스크립트, 이벤트 속성, style 속성, iframe, 폼, 이미지(그리고 허용 목록에 없는 모든 것). 편집기 JSON 스키마의 링크 스킴과 같다.
허용 목록이 바뀌면 저장본은 재색인 명령으로 다시 만든다.
"""

import nh3

ALLOWED_TAGS = frozenset(
    {
        "h1", "h2", "h3", "h4", "h5", "h6",
        "p", "br",
        "ul", "ol", "li",
        "table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption",
        "strong", "em", "b", "i",
        "code", "pre",
        "a",
    }
)  # fmt: skip
# `rel`은 허용 속성에 넣지 않는다. nh3가 link_rel로 직접 붙인다(속성에 있으면 오류).
ALLOWED_ATTRIBUTES = {"a": {"href"}, "*": {"data-loc"}}
ALLOWED_URL_SCHEMES = frozenset({"http", "https", "mailto"})
# 태그만 벗기지 않고 안의 내용까지 버린다(스크립트와 스타일 글자가 본문처럼 보이면 안 된다).
DROP_WITH_CONTENT_TAGS = frozenset({"script", "style", "iframe", "noscript", "object", "embed", "template"})


def sanitize_html(html):
    return nh3.clean(
        html,
        tags=set(ALLOWED_TAGS),
        attributes={tag: set(names) for tag, names in ALLOWED_ATTRIBUTES.items()},
        url_schemes=set(ALLOWED_URL_SCHEMES),
        # 상대 주소와 // 시작 주소는 근거 문서 밖으로 나가는 링크라 막는다(http, https, mailto만 남는다).
        url_relative="deny",
        link_rel="noopener noreferrer",
        set_tag_attribute_values={"a": {"target": "_blank"}},
        clean_content_tags=set(DROP_WITH_CONTENT_TAGS),
        strip_comments=True,
    )
