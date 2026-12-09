"""폴더 시험 공통 도우미: 경로 정합 검사와 큰 트리 만들기."""

import uuid

from django.db import connection

from library.folders.models import Folder
from library.folders.paths import child_path

# 부모 사슬로 루트에서 내려가며 모든 폴더에 닿는지(순환이면 닿지 못한다), 경로가 부모 경로 + 자기 라벨인지, 깊이가 라벨 수와 같은지 센다.
_CONSISTENCY_SQL = """
WITH RECURSIVE reached AS (
    SELECT f.id, f.path, 1 AS depth
    FROM library_folder f
    WHERE f.org_id = %(org)s AND f.parent_id IS NULL
    UNION ALL
    SELECT c.id, c.path, r.depth + 1
    FROM library_folder c
    JOIN reached r ON c.parent_id = r.id
    WHERE c.org_id = %(org)s AND r.depth < 10000
)
SELECT
    (SELECT count(*) FROM library_folder WHERE org_id = %(org)s)
    - (SELECT count(*) FROM reached) AS unreachable,
    (SELECT count(*) FROM reached WHERE nlevel(path) <> depth) AS wrong_depth,
    (SELECT count(*)
     FROM library_folder f
     LEFT JOIN library_folder p ON p.id = f.parent_id
     WHERE f.org_id = %(org)s
       AND f.path <> COALESCE(p.path || replace(f.id::text, '-', ''), replace(f.id::text, '-', '')::ltree)
    ) AS wrong_path
"""


def path_violations(org_id):
    """(닿지 못한 폴더 수, 깊이가 어긋난 폴더 수, 경로가 어긋난 폴더 수). 정합하면 (0, 0, 0)이다."""
    with connection.cursor() as cursor:
        cursor.execute(_CONSISTENCY_SQL, {"org": org_id})
        return cursor.fetchone()


def build_subtree(org, parent, size, fanout=10, name_prefix="하위"):
    """parent 아래에 size개 폴더(parent 자신 제외)를 폭 fanout의 층으로 한 번에 만든다. 만든 폴더 목록을 돌려준다."""
    created = []
    frontier = [parent]
    counter = 0
    while len(created) < size:
        next_frontier = []
        for node in frontier:
            for _ in range(fanout):
                if len(created) >= size:
                    break
                counter += 1
                folder_id = uuid.uuid4()
                folder = Folder(
                    id=folder_id,
                    org=org,
                    parent=node,
                    path=child_path(node.path, folder_id),
                    name=f"{name_prefix}{counter}",
                )
                created.append(folder)
                next_frontier.append(folder)
            if len(created) >= size:
                break
        frontier = next_frontier
    Folder.objects.bulk_create(created)
    return created
