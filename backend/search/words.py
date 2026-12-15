"""키워드 갈래의 낱말 정규화(이슈 43). 형태소 분석기 없이 접미사 규칙과 불용어 목록만 쓴다(구현 선택, 근거는 시스템 아키텍처 3.3).

LIKE는 부분 문자열이라 "회의실을"은 "회의실은"·"회의실 예약"에 걸리지 않는다. 그래서 낱말에서 조사나 어미를 한 번 떼어 낸다. 떼어 낸 어간은 원래 낱말의 부분 문자열이라
LIKE 걸림을 넓히기만 한다. 규칙은 낱말 종류로 정했다. 평가 질문 하나만을 위한 규칙은 없지만, 목록은 질의별 진단 표(평가 질문의 낱말과 청크 수)를 본 뒤에 썼고
평가셋 20건으로만 확인했으니 일반화는 새 질의로 확인된 바 없다.

- 순한글 낱말은 가장 긴 접미사(조사 또는 어미) 하나만 뗀다(한 번). 떼고 남는 어간이 2글자 미만이면 떼지 않는다("마을", "가을", "이사", "회의", "한도"가 그대로 남는 까닭).
- 영문자를 포함한 영숫자 머리(2글자 이상) 뒤에 한글 꼬리가 붙었고 꼬리 전체가 조사 하나일 때만 꼬리를 뗀다("VPN을" -> "VPN", "ERP에서는" -> "ERP"). 어미는 떼지 않는다.
  그 밖의 영문·숫자·섞인 낱말(코드 "KH03", "500만원", "A등급을")은 그대로 둔다.
- 알려진 오탈: 3글자 이상 명사가 조사 모양 글자로 끝나면 잘못 잘린다("고양이" -> "고양", "그대로" -> "그대"). 잘린 어간도 부분 문자열이라 잡음만 늘고 놓치지는 않는다.
- 불용어는 내용어로 읽힐 수 없는 기능어 두 부류만이다: 의문사, 하다·되다·있다·없다·이다의 활용형. 후자는 "되나요" 같은 낱말이 질문형 문서의 문장 끝에 그대로 있어
  한 낱말만 맞는 청크를 만들기 때문이다. "이전", "이상", "정도", "미리"처럼 내용어로도 쓰이는 낱말은 불용어가 아니다. 불용어는 떼기 전 낱말과 뗀 뒤 어간에서 본다.
"""

import re

# 낱말은 글자와 숫자만이다(밑줄과 문장부호, LIKE 와일드카드 %·_는 낱말이 아니다). 그래서 LIKE 패턴에 이스케이프할 문자가 없다.
WORD = re.compile(r"[^\W_]+")
_HANGUL = re.compile(r"[가-힣]+")
# 영문자를 하나 이상 포함한 2글자 이상의 영숫자 머리 + 한글 꼬리("VPN을", "KH03을", "B2B와"). "10만"·"3과"(영문자 없음)와 "A를"(머리 1글자)은 해당 없다.
_LATIN_HEAD = re.compile(r"((?=[0-9]*[A-Za-z])[A-Za-z0-9]{2,})([가-힣]+)")

MIN_STEM = 2

# 조사. 겹조사를 먼저 쓰도록 길이순으로 정렬해 쓴다.
PARTICLES = (
    "에서는 에서도 에서의 에서 에게서 에게는 에게 한테서 한테 으로는 으로도 으로서 으로써 으로의 으로 로는 로도 로서 로써 로의 "
    "까지는 까지도 까지의 까지 부터는 부터도 부터 보다 처럼 만큼 마다 조차 이라도 이라고 이라는 이라 라도 라고 이나 이며 이란 에는 에도 에만 에의 "
    "와는 과는 와의 과의 께서 은 는 이 가 을 를 의 에 도 만 로 와 과 나"
).split()

# 어미(용언 활용). 하다·되다 파생 동사와 일반 어미.
ENDINGS = (
    "하나요 되나요 하는지 되는지 하려면 으려면 려면 하면서 하면 되면 으면 면 해야만 해야 돼야 하는데 하더라도 하겠습니다 합니다 합니까 됩니다 됩니까 "
    "입니다 입니까 인가요 이에요 한다 된다 했다 됐다 하여 해서 해도 해요 돼요 했는지 하고 하며 하는 되는 하게 되게 할까요 할지 할 한 된 될 하기 되기 하지 되지 해 "
    "습니다 습니까 어요 아요"
).split()

SUFFIXES = tuple(sorted(set(PARTICLES + ENDINGS), key=len, reverse=True))

STOP_WORDS = frozenset(
    (
        # 의문사
        "어떻게 어떤 어떠한 어느 어디 어디서 언제 누구 누가 무엇 무슨 뭐 왜 얼마 얼마나 몇 며칠 어찌 어째서"
        # 하다·되다·있다·없다·이다의 활용형(어간이 한 글자라 어미를 뗄 수 없는 것)
        " 하나요 하는지 합니까 합니다 하면 하려면 해요 해야 하는 한다 할까요 되나요 되는지 됩니까 됩니다 되면 돼요 돼야 된다 되는"
        " 있나요 있는지 있습니까 있습니다 있어요 있는 있으면 있다 없나요 없는지 없습니까 없어요 없는 없으면 없다 인가요 입니까 입니다 이에요 예요"
    ).split()
)


def _strip(token, min_stem):
    mixed = _LATIN_HEAD.fullmatch(token)
    if mixed:
        head, tail = mixed.groups()
        return head if tail in PARTICLES else token
    if not _HANGUL.fullmatch(token):
        return token
    for suffix in SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= min_stem:
            return token[: -len(suffix)]
    return token


def normalize(token):
    """순한글 낱말이면 가장 긴 접미사를 한 번 뗀 어간(2글자 미만이 남으면 그대로), 영문 머리 + 조사면 머리, 아니면 그대로."""
    return _strip(token, MIN_STEM)


def is_stop(word):
    return word in STOP_WORDS


def extract(query):
    """질의의 낱말을 정규화하고 불용어를 빼고 중복을 지운 목록(앞선 위치 유지). 한 글자 낱말은 더 긴 낱말이 있으면 뺀다."""
    kept = []
    for token in WORD.findall(query):
        word = normalize(token)
        if is_stop(token) or is_stop(word) or word in kept:
            continue
        kept.append(word)
    longer = [word for word in kept if len(word) > 1]
    return longer or kept
