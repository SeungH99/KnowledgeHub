"""Django 시스템 검사: 배포 설정의 켜진 형식 목록(manage.py check, migrate, runserver가 시작할 때 돌린다)."""

from django.conf import settings
from django.core import checks

from library.formats import names


@checks.register()
def check_enabled_formats(app_configs, **kwargs):
    return [
        checks.Error(problem, hint="KH_ENABLED_FORMATS는 소문자 형식 이름을 쉼표로 이은 값입니다.", id="library.E001")
        for problem in names.validate_enabled_formats(settings.ENABLED_FORMATS)
    ]
