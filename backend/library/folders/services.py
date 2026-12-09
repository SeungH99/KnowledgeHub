"""폴더 서비스(시스템 아키텍처 5.6, 6.1). 잠금 순서: 조직 advisory lock -> 부모 Folder 행."""

import uuid

from library.folders.models import Folder, Visibility
from library.folders.paths import child_path


def ensure_root_folder(org):
    """조직의 루트 폴더를 돌려준다. 없으면 만든다(이름은 조직 이름, 범위는 ORG, 만든 사람 없음)."""
    root = Folder.objects.filter(org=org, parent__isnull=True).first()
    if root is None:
        folder_id = uuid.uuid4()
        root = Folder.objects.create(
            id=folder_id,
            org=org,
            parent=None,
            path=child_path(None, folder_id),
            name=org.name,
            visibility=Visibility.ORG,
        )
    return root
