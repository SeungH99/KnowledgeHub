"""폴더에 문서가 있는지 묻는 자리(시스템 아키텍처 5.6 지우기, 매일 정리).

폴더 서비스가 이 두 함수만 부른다. 문서 모델은 library/documents에 있고 폴더 지우기와 매일 정리는 여기를 거친다.
"""

from library.documents.models import Document


def count_documents(org_id, folder_id):
    """폴더 바로 아래의, 지우지 않은 문서 수(DRAFT와 UPLOAD_PENDING 포함)."""
    return Document.objects.filter(org_id=org_id, folder_id=folder_id, deleted_at__isnull=True).count()


def folder_ids_with_documents(org_id):
    """아직 물리 정리되지 않은 문서(소프트 삭제 문서 포함)가 하나라도 있는 폴더 id 집합."""
    return set(Document.objects.filter(org_id=org_id).values_list("folder_id", flat=True).distinct())
