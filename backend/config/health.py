from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse
from django.views.decorators.http import require_safe

# 질의·색인이 기대는 확장 3개(OPEN-03). 하나라도 없으면 준비되지 않은 것이다.
REQUIRED_EXTENSIONS = ("vector", "pg_bigm", "ltree")


def missing_extensions():
    with connection.cursor() as cursor:
        cursor.execute("SELECT extname FROM pg_extension WHERE extname = ANY(%s)", [list(REQUIRED_EXTENSIONS)])
        present = {row[0] for row in cursor.fetchall()}
    return [name for name in REQUIRED_EXTENSIONS if name not in present]


def has_unapplied_migrations():
    executor = MigrationExecutor(connection)
    return bool(executor.migration_plan(executor.loader.graph.leaf_nodes()))


@require_safe
def live(request):
    return JsonResponse({"status": "ok"})


@require_safe
def ready(request):
    checks = {"database": "ok", "migrations": "ok", "extensions": {"missing": []}}
    try:
        missing = missing_extensions()
        unapplied = has_unapplied_migrations()
    except DatabaseError:
        checks = {"database": "unavailable", "migrations": "unknown", "extensions": {"missing": []}}
        return JsonResponse({"status": "unavailable", "checks": checks}, status=503)
    if unapplied:
        checks["migrations"] = "unapplied"
    checks["extensions"]["missing"] = missing
    ok = not unapplied and not missing
    return JsonResponse({"status": "ok" if ok else "unavailable", "checks": checks}, status=200 if ok else 503)
