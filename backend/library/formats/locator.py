"""위치(locator) 종류 5개와 검증기. 위치 종류를 정의하는 곳은 이 파일 하나다(확장 D43, ERD 2.2절).

`ChunkBlock.locator`의 CHECK 마이그레이션(다음 이슈), 형식 모듈, `GET formats/` 응답이 모두 여기서 나온다.
CHECK에는 `check_sql()`이 만든 조각을 그대로 쓴다. 모양(`page >= 1`, bbox 네 값 등)은 CHECK가 아니라 `validate_locator()`가 맡는다(ERD 3절).

data-loc 앵커(`anchor()`)는 위치를 정렬한 JSON 문자열로 쓴 값이다. 저장 HTML의 `data-loc` 속성과 청크 블록의 locator를 이 함수 하나로 대조한다.
"""

import json
import math
import re

LOCATOR_KINDS = ("page", "heading", "sheet_range", "slide", "line")

# ChunkBlock CHECK의 원천. 마이그레이션은 이 조각을 그대로 쓴다(열 이름은 check_sql의 인자).
LOCATOR_KIND_CHECK_SQL = "(locator ->> 'kind') IN (" + ", ".join(f"'{kind}'" for kind in LOCATOR_KINDS) + ")"

_A1 = r"[A-Z]{1,3}[1-9][0-9]*"
_RANGE = re.compile(rf"{_A1}(:{_A1})?")


class InvalidLocator(ValueError):
    """위치가 종류별 모양을 어긴다."""


def check_sql(column="locator"):
    """CHECK 제약에 넣을 SQL 조각. 열 이름만 바꿀 수 있다."""
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", column):
        raise ValueError(f"열 이름이 올바르지 않습니다: {column!r}")
    return LOCATOR_KIND_CHECK_SQL.replace("locator ->>", f"{column} ->>", 1)


def _is_int(value, minimum):
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _require_keys(value, required, optional=()):
    keys = set(value) - {"kind"}
    missing = set(required) - keys
    extra = keys - set(required) - set(optional)
    if missing or extra:
        raise InvalidLocator(f"{value['kind']} 위치의 키가 맞지 않습니다(없음 {sorted(missing)}, 넘침 {sorted(extra)}).")


def _validate_bbox(bbox):
    if not isinstance(bbox, dict) or set(bbox) != {"x0", "y0", "x1", "y1"}:
        raise InvalidLocator("bbox는 x0, y0, x1, y1 네 값이 함께 있어야 합니다.")
    if not all(_is_number(v) for v in bbox.values()):
        raise InvalidLocator("bbox 값은 유한한 숫자여야 합니다.")
    if bbox["x0"] > bbox["x1"] or bbox["y0"] > bbox["y1"]:
        raise InvalidLocator("bbox는 x0 <= x1, y0 <= y1이어야 합니다.")


def _validate_page(value):
    _require_keys(value, ("page", "para"), ("bbox",))
    if not _is_int(value["page"], 1):
        raise InvalidLocator("page는 1 이상의 정수여야 합니다.")
    if not _is_int(value["para"], 1):
        raise InvalidLocator("para는 1 이상의 정수여야 합니다.")
    if "bbox" in value:
        _validate_bbox(value["bbox"])


def _validate_heading(value):
    _require_keys(value, ("path", "para"))
    path = value["path"]
    if not isinstance(path, list) or not all(isinstance(item, str) and item for item in path):
        raise InvalidLocator("path는 비어 있지 않은 문자열의 목록이어야 합니다.")
    if not _is_int(value["para"], 1):
        raise InvalidLocator("para는 1 이상의 정수여야 합니다.")


def _validate_sheet_range(value):
    _require_keys(value, ("sheet", "range"))
    if not isinstance(value["sheet"], str) or not value["sheet"]:
        raise InvalidLocator("sheet는 비어 있지 않은 문자열이어야 합니다.")
    if not isinstance(value["range"], str) or not _RANGE.fullmatch(value["range"]):
        raise InvalidLocator("range는 A1 또는 A1:F50 꼴이어야 합니다.")


def _validate_slide(value):
    _require_keys(value, ("slide",))
    if not _is_int(value["slide"], 1):
        raise InvalidLocator("slide는 1 이상의 정수여야 합니다.")


def _validate_line(value):
    _require_keys(value, ("start", "end"))
    if not _is_int(value["start"], 1) or not _is_int(value["end"], 1):
        raise InvalidLocator("start와 end는 1 이상의 정수여야 합니다.")
    if value["end"] < value["start"]:
        raise InvalidLocator("end는 start 이상이어야 합니다.")


VALIDATORS = {
    "page": _validate_page,
    "heading": _validate_heading,
    "sheet_range": _validate_sheet_range,
    "slide": _validate_slide,
    "line": _validate_line,
}


def validate_locator(value):
    """위치가 5개 종류 중 하나의 모양이면 조용히 돌아오고, 아니면 InvalidLocator를 던진다."""
    if not isinstance(value, dict):
        raise InvalidLocator("위치는 객체여야 합니다.")
    kind = value.get("kind")
    if kind not in VALIDATORS:
        raise InvalidLocator(f"알 수 없는 위치 종류입니다: {kind!r}")
    VALIDATORS[kind](value)


def anchor(value):
    """저장 HTML의 data-loc 속성값. 키 순서와 상관없이 같은 위치는 같은 문자열이다."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def parse_anchor(text):
    """data-loc 속성값을 위치로 되돌린다. 읽을 수 없거나 모양이 틀리면 InvalidLocator."""
    try:
        value = json.loads(text)
    except ValueError as error:
        raise InvalidLocator("data-loc을 JSON으로 읽을 수 없습니다.") from error
    validate_locator(value)
    return value


def label(value):
    """위치를 사람이 읽는 한 줄로(인용 패널의 위치 표시). 모양은 validate_locator가 보장한 값이어야 한다."""
    kind = value["kind"]
    if kind == "page":
        return f"{value['page']}쪽"
    if kind == "heading":
        return " > ".join(value["path"])
    if kind == "sheet_range":
        return f"{value['sheet']} {value['range']}"
    if kind == "slide":
        return f"슬라이드 {value['slide']}"
    if kind == "line":
        return f"{value['start']}줄" if value["start"] == value["end"] else f"{value['start']}~{value['end']}줄"
    raise InvalidLocator(f"알 수 없는 위치 종류입니다: {kind!r}")
