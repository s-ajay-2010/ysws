"""RSVP_ONLY=true: only the RSVP page is served, and nothing else needs configuring.

These boot real processes with an otherwise empty environment, because the
point is that the production settings start with no other variable set.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = """
import json, django
django.setup()
from django.conf import settings
from django.test import Client
c = Client()
out = {"urlconf": settings.ROOT_URLCONF, "db": settings.DATABASES["default"]["NAME"]}
for path in ["/", "/rsvp", "/rsvp/", "/landing/", "/healthz", "/home", "/shop/", "/admin",
             "/django-admin/", "/api/v1/auth/login", "/api/v1/shop/items/", "/docs"]:
    r = c.get(path, secure=True, HTTP_HOST="rsvp.example.org")
    out[path] = [r.status_code, r.get("Location", "")]
page = c.get("/rsvp", secure=True, HTTP_HOST="rsvp.example.org").content.decode()
out["faq"] = "<h2>FAQ</h2>" in page
out["nav_links"] = 'href="/shop/"' in page or 'href="/docs"' in page
out["rsvp_link"] = 'href="https://rsvp.example/form"' in page
out["css"] = c.get("/static/web/style.css", secure=True, HTTP_HOST="rsvp.example.org").status_code
missing = c.get("/nope", secure=True, HTTP_HOST="rsvp.example.org")
out["custom_404"] = missing.status_code == 404 and "web/404.svg" in missing.content.decode()
print("RESULT" + json.dumps(out))
"""


def _boot(settings_module: str, **env: str) -> dict:
    clean = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(ROOT)}
    clean.update({"DJANGO_SETTINGS_MODULE": settings_module, **env})
    proc = subprocess.run(  # noqa: S603 - fixed command, no outside input
        [sys.executable, "-c", SCRIPT],
        env=clean,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    line = next((x for x in proc.stdout.splitlines() if x.startswith("RESULT")), None)
    assert line, proc.stderr[-3000:]
    return json.loads(line.removeprefix("RESULT"))


def test_production_boots_with_only_rsvp_only_set():
    out = _boot("config.settings.prod", RSVP_ONLY="true", RSVP_URL="https://rsvp.example/form")
    assert out["urlconf"] == "config.urls_rsvp"
    assert out["db"] == ":memory:"
    assert out["/rsvp"][0] == 200 and out["/healthz"][0] == 200
    for path in ("/", "/rsvp/", "/landing/"):
        assert out[path] == [302, "/rsvp"], path
    for path in (
        "/home",
        "/shop/",
        "/admin",
        "/django-admin/",
        "/api/v1/auth/login",
        "/api/v1/shop/items/",
        "/docs",
    ):
        assert out[path][0] == 404, path
    assert out["faq"] and out["rsvp_link"] and not out["nav_links"]
    assert out["css"] == 200  # static files work even without collectstatic
    assert out["custom_404"]


def test_production_still_refuses_to_boot_without_rsvp_only():
    clean = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(ROOT),
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    }
    proc = subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        env=clean,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode != 0
    assert "Refusing to start in production" in proc.stderr


def test_system_checks_pass_in_rsvp_only_mode():
    """`runserver` runs these first, so a failure here means the dev server won't start."""
    for settings_module in ("config.settings.dev", "config.settings.prod"):
        clean = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(ROOT),
            "DJANGO_SETTINGS_MODULE": settings_module,
            "RSVP_ONLY": "true",
        }
        proc = subprocess.run(
            [sys.executable, "manage.py", "check"],
            env=clean,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert proc.returncode == 0, (settings_module, proc.stderr[-2000:])
