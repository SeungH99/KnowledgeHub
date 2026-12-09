"""폴더에 문서가 있는지 묻는 자리(시스템 아키텍처 5.6 지우기, 매일 정리).

Document 모델은 문서 이슈(이슈 4)에서 생긴다. 그때까지 폴더에는 문서가 없으므로 두 함수는 비어 있다고 답한다.
문서 이슈가 이 두 함수의 몸통을 채운다(호출하는 폴더 서비스와 시험은 바꾸지 않는다).
"""


def count_documents(org_id, folder_id):
    """폴더 바로 아래의, 지우지 않은 문서 수(DRAFT와 UPLOAD_PENDING 포함)."""
    return 0


def folder_ids_with_documents(org_id):
    """아직 물리 정리되지 않은 문서(소프트 삭제 문서 포함)가 하나라도 있는 폴더 id 집합."""
    return set()
