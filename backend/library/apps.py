from django.apps import AppConfig


class LibraryConfig(AppConfig):
    name = "library"

    def ready(self):
        from library import signals  # noqa: F401
        from library.formats import checks  # noqa: F401
