"""열람 ACL 집합 SQL. 조건 6개의 SQL은 이 파일 한 곳에만 있다(시스템 아키텍처 2절·3.2, ERD 5절).

키워드·벡터 후보, 청크·문서 판정, 폴더 가시성이 모두 `allowed_sql()`을 부분 질의로 쓴다. 이 파일 밖에는 ACL 조건(`is_active`, `lifecycle`,
`deleted_at`, 부서 EXISTS, 활성 색인 조인)이 나오지 않는다. 모든 함수는 (SQL 조각, 위치 매개변수 목록)을 돌려주고 호출하는 쪽은
조각을 질의에 끼워 넣을 뿐이다. 조각은 `search` 밖으로 내보내지 않는다(공개 함수는 QuerySet이나 값만 돌려준다).

SQL 안의 `%`는 모두 매개변수 표지이거나 `%%`(리터럴)다. 질의마다 조건에 쓰는 값은 전부 매개변수다.
"""


from dataclasses import replace


def allowed_sql(scope, *, editable=False):
    """사용자가 열람할 수 있는 문서의 (문서 ID, 활성 버전 ID, 활성 색인 작업 ID)를 내는 SELECT.

    조건 1 활성 멤버십, 2 같은 조직·지우지 않음, 3 READY와 활성 색인, 4 조직 공개 또는 지정 부서 소속, 6 폴더 범위(있을 때만).
    조건 5(청크가 활성 색인에 속함)는 청크를 조인하는 쪽이 `index_job_id = active_index_job_id`로 건다(`chunks_sql`, 키워드·벡터 후보).

    `editable`은 편집기의 판정이다(시스템 아키텍처 5.5). 조건 3만 다르다: 저장 전(DRAFT) 문서와 첫 버전이 아직 색인되지 않은 READY 문서도
    편집기가 열어야 하므로 활성 색인을 요구하지 않고 DRAFT를 더한다. 조건 4는 한 가지만 면제한다: 저장 전(DRAFT) 문서를 만든 사람은 자기 문서를
    부서 소속과 상관없이 연다(`ORG_ALL` 관리자가 자기 부서가 아닌 부서가 기본 범위인 폴더에 새 문서를 만들 수 있게 한다. 저장 전 문서는 만든 사람만
    편집하고 검색·인용에는 나오지 않는다). 저장해 `READY`가 되면 일반 규칙이다. 조건 1·2와 폴더 범위는 같다.
    """
    lifecycle_clause = (
        "AND d.lifecycle IN ('READY', 'DRAFT')"
        if editable
        else "AND d.lifecycle = 'READY'\n          AND d.active_index_job_id IS NOT NULL"
    )
    folder_clause = ""
    params = [scope.org_id, scope.org_id, scope.user_id]
    if scope.folder_id is not None:
        folder_clause = (
            "AND f.path <@ (SELECT sf.path FROM library_folder sf WHERE sf.org_id = d.org_id AND sf.id = %s)"
        )
        params.append(scope.folder_id)
    params.extend([scope.user_id])
    creator_clause = ""
    if editable:
        creator_clause = "OR (d.lifecycle = 'DRAFT' AND d.created_by_user_id = %s)"
        creator_params = [scope.user_id]
    else:
        creator_params = []
    sql = f"""
        SELECT d.id AS document_id, d.active_version_id, d.active_index_job_id
        FROM library_document d
        JOIN library_folder f ON f.org_id = d.org_id AND f.id = d.folder_id
        WHERE d.org_id = %s
          AND EXISTS (
            SELECT 1 FROM organizations_membership m WHERE m.org_id = %s AND m.user_id = %s AND m.is_active
          )
          AND d.deleted_at IS NULL
          {lifecycle_clause}
          {folder_clause}
          AND (
            d.visibility = 'ORG'
            OR EXISTS (
              SELECT 1
              FROM library_documentdepartment dd
              JOIN organizations_departmentmembership dm
                ON dm.org_id = dd.org_id AND dm.department_id = dd.department_id AND dm.user_id = %s
              WHERE dd.org_id = d.org_id AND dd.document_id = d.id
            )
            {creator_clause}
          )
    """
    return sql, [*params, *creator_params]


def documents_sql(scope, ids=None, *, editable=False):
    """허용 문서 ID만 내는 SELECT. ids가 있으면 그 안으로 좁힌다. editable은 편집기 판정이다(allowed_sql)."""
    allowed, params = allowed_sql(scope, editable=editable)
    sql = f"SELECT a.document_id FROM ({allowed}) a"
    if ids is not None:
        sql += " WHERE a.document_id = ANY(%s::uuid[])"
        params = [*params, list(ids)]
    return sql, params


def active_chunks_from(scope):
    """FROM 절 조각: 허용 문서(별칭 a)와 그 문서의 활성 색인·활성 버전에 속한 청크(별칭 c)의 조인(조건 5).

    키워드·벡터 후보와 청크 판정이 이 조각을 쓴다. 청크의 org_id도 조직과 맞춘다.
    """
    allowed, params = allowed_sql(scope)
    sql = f"""
        FROM ({allowed}) a
        JOIN library_chunk c
          ON c.org_id = %s AND c.document_id = a.document_id
         AND c.index_job_id = a.active_index_job_id AND c.version_id = a.active_version_id
    """
    return sql, [*params, scope.org_id]


def chunks_sql(scope, ids):
    """허용 청크 ID만 내는 SELECT."""
    source, params = active_chunks_from(scope)
    return f"SELECT c.id {source} WHERE c.id = ANY(%s::uuid[])", [*params, list(ids)]


def folders_sql(scope):
    """보이는 폴더 ID를 내는 SELECT(시스템 아키텍처 3.2 "폴더 가시성"). 폴더 범위 조건은 쓰지 않는다.

    관리자(활성 ADMIN 멤버십)는 지우지 않은 모든 폴더, 그 밖은 위 ACL로 열람할 수 있는 문서가 하위(`path <@`)에 하나라도 있는 폴더다.
    """
    allowed, params = allowed_sql(replace(scope, folder_id=None))
    sql = f"""
        WITH allowed AS MATERIALIZED ({allowed})
        SELECT f.id
        FROM library_folder f
        WHERE f.org_id = %s AND f.deleted_at IS NULL
          AND (
            EXISTS (
              SELECT 1 FROM organizations_membership am
              WHERE am.org_id = f.org_id AND am.user_id = %s AND am.is_active AND am.role = 'ADMIN'
            )
            OR EXISTS (
              SELECT 1
              FROM allowed a
              JOIN library_document ad ON ad.id = a.document_id
              JOIN library_folder df ON df.org_id = ad.org_id AND df.id = ad.folder_id
              WHERE df.path <@ f.path
            )
          )
    """
    return sql, [*params, scope.org_id, scope.user_id]
