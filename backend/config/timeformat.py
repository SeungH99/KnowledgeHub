"""응답에 싣는 시각 문자열. UTC ISO 8601이고 끝은 Z다(API 명세서 1절)."""


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")
