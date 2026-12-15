"""운영 이미지(backend prod 단계)가 운영 조건을 지키는지 확인한다.

이미지 안에서 실행한다. 스크립트는 운영 이미지에 들어 있지 않으므로 표준 입력으로 넘긴다. 설정을 읽으려면 필수 환경 변수(DJANGO_SECRET_KEY, POSTGRES_*)가 있어야 하지만
DB에는 연결하지 않는다. 값은 가짜여도 된다.

    docker run --rm --interactive --env DJANGO_SECRET_KEY=x --env POSTGRES_DB=x --env POSTGRES_USER=x \\
      --env POSTGRES_PASSWORD=x --env POSTGRES_HOST=x --env POSTGRES_PORT=5432 <backend 이미지> python - < deploy/check_prod_image.py

확인하는 것:
- root가 아닌 사용자로 실행된다.
- INSTALLED_APPS의 모든 앱이 이미지 안(/app)에 있다. Django 앱을 새로 만들고 backend/Dockerfile prod 단계에 COPY 한 줄을 빠뜨리면 여기서 실패한다.
- 배포 스크립트와 정기 워크플로가 실행하는 관리 명령이 모두 있다.
- pytest와 시험 코드(/app/tests)가 들어 있지 않다.
gunicorn으로 시작하는지는 backend/tests/test_query_limits.py가 Dockerfile의 CMD로 이미 확인한다.
"""

import importlib.util
import os
import sys
from pathlib import Path

APP_DIR = "/app"
# 이 접두로 시작하는 앱은 외부 패키지다. 나머지는 이 저장소의 앱이라 APP_DIR 안에 있어야 한다.
THIRD_PARTY = ("django.", "rest_framework")
# deploy.sh(migrate), 정기 워크플로(cleanup_daily), 처음 한 번 하는 시드와 질의 스모크가 컨테이너 안에서 실행하는 명령이다.
REQUIRED_COMMANDS = (
    "migrate",
    "run_index_worker",
    "cleanup_daily",
    "seed_demo",
    "seed_questions",
    "seed_corpus",
    "smoke_query",
)


def is_third_party(name):
    return name == "rest_framework" or name.startswith(THIRD_PARTY)


def app_failures(installed_apps, find_spec, app_dir):
    """INSTALLED_APPS 중 이미지에서 찾을 수 없거나 app_dir 밖에서 찾히는 이 저장소의 앱을 설명한 목록."""
    failures = []
    for name in installed_apps:
        if is_third_party(name):
            continue
        spec = find_spec(name)
        origin = getattr(spec, "origin", None) if spec is not None else None
        if spec is None:
            failures.append(f"앱 {name}이(가) 이미지에 없습니다. backend/Dockerfile prod 단계에 COPY {name} 을 더하세요.")
        elif not origin or not str(origin).startswith(app_dir.rstrip("/") + "/"):
            failures.append(f"앱 {name}이(가) {app_dir} 밖({origin})에서 찾혔습니다.")
    return failures


def command_failures(available, required):
    return [f"관리 명령 {name}이(가) 없습니다." for name in required if name not in available]


def main():
    failures = []
    if os.getuid() == 0:
        failures.append("root로 실행 중입니다.")
    if importlib.util.find_spec("pytest") is not None:
        failures.append("pytest가 설치돼 있습니다.")
    if Path(APP_DIR, "tests").exists():
        failures.append("테스트 코드(/app/tests)가 들어 있습니다.")

    sys.path.insert(0, APP_DIR)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    from django.conf import settings
    from django.core.management import get_commands

    # 앱 하나가 빠지면 setup이 먼저 실패한다. 어느 앱인지 알려 주려고 setup 전에 각각 찾아 본다.
    failures += app_failures(settings.INSTALLED_APPS, importlib.util.find_spec, APP_DIR)
    if not failures:
        django.setup()
        failures += command_failures(set(get_commands()), REQUIRED_COMMANDS)

    if failures:
        raise SystemExit("\n".join(failures))
    print(f"운영 이미지 확인 통과: root 아님, 앱 {len(settings.INSTALLED_APPS)}개와 관리 명령 {len(REQUIRED_COMMANDS)}개 있음, pytest와 테스트 코드 없음")


if __name__ == "__main__":
    main()
