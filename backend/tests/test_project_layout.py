import importlib

from django.conf import settings

SEVEN_APPS = [
    "organizations",
    "library",
    "search",
    "answers",
    "conversations",
    "evaluation",
    "idempotency",
]
LIBRARY_PACKAGES = ["folders", "documents", "formats", "viewer", "converters", "upload_batch", "editing"]


def test_seven_project_apps_are_installed():
    project_apps = [app for app in settings.INSTALLED_APPS if app in SEVEN_APPS]

    assert project_apps == SEVEN_APPS


def test_no_project_app_beyond_the_seven_is_installed():
    builtin_prefixes = ("django.", "rest_framework")
    project_apps = [app for app in settings.INSTALLED_APPS if not app.startswith(builtin_prefixes)]

    assert sorted(project_apps) == sorted(SEVEN_APPS)


def test_library_has_package_placeholders_not_apps():
    for name in LIBRARY_PACKAGES:
        importlib.import_module(f"library.{name}")
        assert f"library.{name}" not in settings.INSTALLED_APPS
