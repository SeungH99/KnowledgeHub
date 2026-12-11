"""HTTP Range 해석(RFC 9110 14절). 구간 하나(`bytes=a-b`, `a-`, `-n`)만 받는다. 모양이 틀렸거나 구간이 여럿이면 Range를 무시하고(200 전체) 만족할 수 없으면 416이다."""

import re

_RANGE = re.compile(r"bytes=(\d*)-(\d*)")
UNSATISFIABLE = "unsatisfiable"


def parse_range(header, size):
    """(first, last) 닫힌 구간, UNSATISFIABLE, 또는 Range를 무시할 때 None."""
    if not header:
        return None
    match = _RANGE.fullmatch(header.strip())
    if match is None:
        return None
    start, end = match.groups()
    if start == "" and end == "":
        return None
    if start == "":
        length = int(end)
        if length == 0 or size == 0:
            return UNSATISFIABLE
        return max(size - length, 0), size - 1
    first = int(start)
    if end == "":
        last = size - 1
    else:
        last = int(end)
        if last < first:
            return None
    if first >= size:
        return UNSATISFIABLE
    return first, min(last, size - 1)
