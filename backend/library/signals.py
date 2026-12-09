"""조직을 만들 때 루트 폴더를 만든다(ERD 2절 Folder: 조직마다 루트 폴더 하나가 조직을 만들 때 생긴다)."""

from django.db.models.signals import post_save
from django.dispatch import receiver

from library.folders.services import ensure_root_folder
from organizations.models import Organization


@receiver(post_save, sender=Organization, dispatch_uid="library.create_root_folder")
def create_root_folder(sender, instance, created, raw=False, **kwargs):
    # raw는 fixture 적재다. 적재하는 데이터가 루트 폴더를 포함하므로 여기서 만들지 않는다.
    if created and not raw:
        ensure_root_folder(instance)
