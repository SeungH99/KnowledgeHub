"""소프트 삭제 폴더의 물리 삭제(시스템 아키텍처 5.6·8.1). 문서의 물리 정리(`documents`) 뒤에 한다.

조직마다 `library.folders.services.purge_deleted_folders`를 부른다. 그 함수가 조직 트리 잠금(6.1절 1번) 아래 하위에서 위로, 배치마다 별도 트랜잭션으로 지운다.
"""

from django.db import connection

from library.folders import services

_ORGS_SQL = "SELECT DISTINCT org_id FROM library_folder WHERE deleted_at IS NOT NULL"


def purge_soft_deleted_folders(*, now=None):
    """소프트 삭제 폴더 중 하위 폴더와 문서가 모두 없는 것을 물리 삭제하고 지운 폴더 수를 돌려준다."""
    with connection.cursor() as cursor:
        cursor.execute(_ORGS_SQL)
        org_ids = [row[0] for row in cursor.fetchall()]
    return sum(services.purge_deleted_folders(org_id) for org_id in org_ids)
