"""deploy/check_prod_image.py의 판정 함수를 확인한다(컨테이너 없이).

    python -m unittest discover -s deploy/tests -p "test_check_prod_image.py"

Django나 이미지를 쓰지 않는다. 설치된 앱 목록과 찾기 함수를 가짜로 넣는다.
"""

import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check_prod_image.py"


def load():
    spec = importlib.util.spec_from_file_location("check_prod_image", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeSpec:
    def __init__(self, origin):
        self.origin = origin


class CheckProdImageTest(unittest.TestCase):
    def setUp(self):
        self.check = load()

    def test_a_local_app_that_is_not_in_the_image_is_reported(self):
        # 새 Django 앱을 만들고 Dockerfile prod 단계에 COPY를 빠뜨린 경우다.
        installed = ["django.contrib.auth", "rest_framework", "library", "newapp"]
        present = {"django.contrib.auth": "/usr/lib/python3/django/contrib/auth/__init__.py", "rest_framework": "/usr/lib/python3/rest_framework/__init__.py", "library": "/app/library/__init__.py"}

        failures = self.check.app_failures(installed, lambda name: FakeSpec(present[name]) if name in present else None, "/app")

        self.assertEqual(len(failures), 1)
        self.assertIn("newapp", failures[0])

    def test_a_local_app_found_outside_the_app_directory_is_reported(self):
        # 이미지 밖(다른 경로)에서 찾히면 COPY한 것이 아니다.
        failures = self.check.app_failures(["library"], lambda name: FakeSpec("/elsewhere/library/__init__.py"), "/app")

        self.assertEqual(len(failures), 1)
        self.assertIn("library", failures[0])

    def test_every_app_present_gives_no_failure(self):
        installed = ["django.contrib.auth", "library", "search"]
        origins = {"django.contrib.auth": "/usr/lib/python3/django/contrib/auth/__init__.py", "library": "/app/library/__init__.py", "search": "/app/search/__init__.py"}

        self.assertEqual(self.check.app_failures(installed, lambda name: FakeSpec(origins[name]), "/app"), [])

    def test_a_missing_management_command_is_reported(self):
        failures = self.check.command_failures({"migrate", "run_index_worker"}, ("migrate", "run_index_worker", "cleanup_daily"))

        self.assertEqual(len(failures), 1)
        self.assertIn("cleanup_daily", failures[0])

    def test_all_required_commands_present_gives_no_failure(self):
        self.assertEqual(self.check.command_failures(set(self.check.REQUIRED_COMMANDS), self.check.REQUIRED_COMMANDS), [])

    def test_the_required_commands_cover_what_the_deploy_scripts_run(self):
        # deploy.sh, 정기 워크플로, 처음 한 번 하는 시드가 컨테이너 안에서 실행하는 관리 명령이다.
        for name in ("migrate", "run_index_worker", "cleanup_daily", "seed_demo", "seed_questions", "seed_corpus", "smoke_query"):
            self.assertIn(name, self.check.REQUIRED_COMMANDS)


if __name__ == "__main__":
    unittest.main()
