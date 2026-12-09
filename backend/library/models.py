"""library 앱의 모델은 패키지별 모듈(library/folders/models.py 등)에 두고 여기서 모아 Django에 알린다."""

from library.folders.models import Folder, FolderDepartment  # noqa: F401
