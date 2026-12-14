"""비밀번호 해시 설정 관문(이슈 47).

시험을 빠르게 하려고 시험 실행에서만 빠른 해시(MD5)를 쓴다(tests/conftest.py, Django 문서 "Speeding up the tests > Password hashing").
운영 설정은 Django 기본(PBKDF2 계열, 느리게 설계된 해시)을 그대로 쓴다. 이 파일이 그 경계를 지킨다.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import global_settings
from django.contrib.auth.hashers import MD5PasswordHasher, check_password, make_password

BACKEND_ROOT = Path(__file__).resolve().parent.parent
WEAK_HASHERS = {"MD5PasswordHasher", "SHA1PasswordHasher", "UnsaltedMD5PasswordHasher", "UnsaltedSHA1PasswordHasher", "CryptPasswordHasher"}

# 시험 실행과 따로 도는 새 프로세스에서 운영 설정(config.settings)이 실제로 쓰는 해시를 읽는다. 시험 쪽 덮어쓰기가 보이지 않는다.
PROBE = """
import json, django
django.setup()
from django.conf import settings
from django.contrib.auth.hashers import get_hashers, make_password
hashers = get_hashers()
print(json.dumps({
    "hashers": [type(hasher).__name__ for hasher in hashers],
    "configured": settings.PASSWORD_HASHERS,
    "first_iterations": getattr(hashers[0], "iterations", 0),
    "sample": make_password("a-public-example-password"),
}))
"""


def production_hashers():
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings", "PYTHONPATH": str(BACKEND_ROOT)}
    env.pop("PYTEST_XDIST_WORKER", None)
    done = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, env=env, cwd=BACKEND_ROOT, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_production_settings_use_djangos_default_strong_hashers_and_no_weak_one():
    info = production_hashers()

    assert info["hashers"][0] == "PBKDF2PasswordHasher"  # 새로 만드는 해시는 PBKDF2다
    assert info["first_iterations"] >= 600_000  # 느리게 설계된 해시라는 뜻이다(Django 5.2 기본은 100만 회)
    assert info["sample"].startswith("pbkdf2_sha256$")
    assert not WEAK_HASHERS & set(info["hashers"])  # PBKDF2SHA1은 옛 해시를 읽기 위한 Django 기본 목록의 일부다
    assert info["configured"] == global_settings.PASSWORD_HASHERS  # 목록은 Django 기본 그대로다


def test_the_production_settings_module_does_not_override_the_hashers():
    source = (BACKEND_ROOT / "config" / "settings.py").read_text(encoding="utf-8")

    assert not re.search(r"^\s*PASSWORD_HASHERS\b", source, re.MULTILINE)  # 기본값을 쓴다. 덮어쓰면 이 관문이 먼저 알린다


def test_no_production_code_names_a_weak_or_test_hasher():
    # 운영 이미지에는 tests/가 들어가지 않는다(Dockerfile prod). tests/ 밖의 모든 파이썬 파일에 약한 해시 이름이 없어야 한다.
    names = re.compile(r"PASSWORD_HASHERS|MD5PasswordHasher|SHA1PasswordHasher|UnsaltedMD5|UnsaltedSHA1|CryptPasswordHasher")
    offenders = [
        str(path.relative_to(BACKEND_ROOT))
        for path in BACKEND_ROOT.rglob("*.py")
        if "tests" not in path.relative_to(BACKEND_ROOT).parts and names.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []


def test_the_test_run_uses_the_fast_hasher(settings):
    assert settings.PASSWORD_HASHERS == ["django.contrib.auth.hashers.MD5PasswordHasher"]
    encoded = make_password("a-public-example-password")
    assert encoded.startswith(f"{MD5PasswordHasher.algorithm}$")
    assert check_password("a-public-example-password", encoded) is True
    assert check_password("another-password", encoded) is False
