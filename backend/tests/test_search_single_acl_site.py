"""ACL 집합 SQL은 한 곳(search/acl.py)에만 있다(시스템 아키텍처 2절: "모든 ACL SQL 조각은 이 앱 밖에 내보내지 않는다")."""

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
# 열람 ACL의 부서 조건과 조직 공개 조건이 SQL 문자열로 나타나는 표 이름·값. 이 중 하나라도 있으면 ACL 조각이다.
ACL_MARKERS = ("library_documentdepartment", "organizations_departmentmembership", "visibility = 'ORG'")


def production_files():
    for path in BACKEND.rglob("*.py"):
        relative = path.relative_to(BACKEND).as_posix()
        if relative.startswith(("tests/", "node_modules/")) or "/migrations/" in relative:
            continue
        yield relative, path.read_text(encoding="utf-8")


def test_the_acl_set_sql_markers_appear_only_in_search_acl():
    owners = {relative for relative, text in production_files() if any(marker in text for marker in ACL_MARKERS)}

    assert owners == {"search/acl.py"}


def test_the_public_search_functions_all_build_on_the_one_sql_module():
    api = (BACKEND / "search/api.py").read_text(encoding="utf-8")
    hybrid = (BACKEND / "search/hybrid.py").read_text(encoding="utf-8")

    for name in ("documents_sql", "chunks_sql", "folders_sql"):
        assert f"acl.{name}" in api
    assert "acl.active_chunks_from" in hybrid
    assert not re.search(r"\bis_active\b", hybrid + api)
