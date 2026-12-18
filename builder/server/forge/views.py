"""The builder's JSON API and the page shell.

* ``GET  /api/config`` - defaults, whether GitHub is set up, a CSRF token
* ``POST /api/validate`` - ``{blueprint}`` -> errors, ``ysws.json``, endpoints
* ``POST /api/download`` - ``{blueprint}`` -> the backend as a zip
* ``GET  /api/github/login`` and ``/api/github/callback`` - connect GitHub
* ``GET  /api/github/me`` - who's connected and which orgs they can create in
* ``POST /api/github/logout``
* ``POST /api/github/create`` - ``{blueprint, repo: {owner, name, private}}``
"""

from __future__ import annotations

import json
import logging
import secrets

from django.conf import settings
from django.core.cache import cache
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseRedirect,
    JsonResponse,
)
from django.middleware.csrf import get_token
from django.views.decorators.http import require_GET, require_POST

from forge import github
from forge.blueprint import DEFAULT_BLUEPRINT, REPO_NAME_RE, summary, to_ysws
from forge.render import as_zip, render

logger = logging.getLogger(__name__)
MAX_BODY = 256 * 1024


def _error(message: str, status: int = 400, code: str = "invalid", **extra) -> JsonResponse:
    return JsonResponse({"detail": message, "code": code, **extra}, status=status)


def _body(request: HttpRequest) -> dict | None:
    if len(request.body) > MAX_BODY:
        return None
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _checked(request):
    """``(blueprint, ysws, error_response)`` for a POST carrying ``{blueprint}``."""
    data = _body(request)
    if data is None or not isinstance(data.get("blueprint"), dict):
        return None, None, None, _error('Send {"blueprint": {...}} as JSON.')
    ysws, errors = to_ysws(data["blueprint"])
    if errors:
        return data, None, None, _error("Some choices need fixing.", errors=errors)
    return data, data["blueprint"], ysws, None


@require_GET
def config_view(request):
    return JsonResponse(
        {
            "defaults": DEFAULT_BLUEPRINT,
            "github_enabled": github.enabled(),
            "csrf_token": get_token(request),
        }
    )


@require_POST
def validate_view(request):
    data = _body(request)
    if data is None or not isinstance(data.get("blueprint"), dict):
        return _error('Send {"blueprint": {...}} as JSON.')
    ysws, errors = to_ysws(data["blueprint"])
    return JsonResponse(
        {"ok": not errors, "errors": errors, "ysws": ysws, **summary(data["blueprint"])}
    )


@require_POST
def download_view(request):
    _, blueprint, ysws, error = _checked(request)
    if error:
        return error
    slug = summary(blueprint)["slug"]
    response = HttpResponse(
        as_zip(render(blueprint, ysws), f"{slug}-backend"), content_type="application/zip"
    )
    response["Content-Disposition"] = f'attachment; filename="{slug}-backend.zip"'
    return response


# -- GitHub ----------------------------------------------------------------------------


def _callback_uri(request) -> str:
    base = settings.BUILDER_PUBLIC_URL or request.build_absolute_uri("/").rstrip("/")
    return f"{base}/api/github/callback"


@require_GET
def github_login(request):
    if not github.enabled():
        return _error("GitHub isn't set up on this builder.", 503, "github_disabled")
    state = secrets.token_urlsafe(24)
    request.session[github.SESSION_STATE] = state
    return HttpResponseRedirect(github.authorize_url(state, _callback_uri(request)))


@require_GET
def github_callback(request):
    expected = request.session.pop(github.SESSION_STATE, "")
    state = request.GET.get("state", "")
    if not expected or not secrets.compare_digest(expected, state):
        return HttpResponseBadRequest("This GitHub sign-in link expired. Start again.")
    if request.GET.get("error") or not request.GET.get("code"):
        return HttpResponseRedirect(f"{settings.BUILDER_APP_URL}?github=cancelled")
    try:
        token = github.exchange_code(request.GET["code"], _callback_uri(request))
    except github.GitHubError as exc:
        logger.warning("github oauth failed: %s", exc.code)
        return HttpResponseRedirect(f"{settings.BUILDER_APP_URL}?github=failed")
    request.session.cycle_key()
    github.store_token(request.session, token)
    return HttpResponseRedirect(f"{settings.BUILDER_APP_URL}?github=connected")


@require_GET
def github_me(request):
    token = github.load_token(request.session)
    if not token:
        return JsonResponse({"connected": False})
    client = github.GitHub(token)
    try:
        user = client.user()
        orgs = client.orgs()
    except github.GitHubError as exc:
        if exc.status == 401:
            request.session.pop(github.SESSION_TOKEN, None)
            return JsonResponse({"connected": False})
        return _error(exc.message, exc.status, exc.code)
    return JsonResponse(
        {
            "connected": True,
            "login": user.get("login"),
            "avatar_url": user.get("avatar_url"),
            "owners": [user.get("login")] + [o.get("login") for o in orgs if o.get("login")],
        }
    )


@require_POST
def github_logout(request):
    request.session.pop(github.SESSION_TOKEN, None)
    return JsonResponse({"connected": False})


@require_POST
def github_create(request):
    token = github.load_token(request.session)
    if not token:
        return _error("Connect GitHub first.", 401, "github_auth")
    data, blueprint, ysws, error = _checked(request)
    if error:
        return error
    repo = data.get("repo") if isinstance(data.get("repo"), dict) else {}
    name = str(repo.get("name") or "").strip()
    owner = str(repo.get("owner") or "").strip()
    if not REPO_NAME_RE.match(name) or name in (".", ".."):
        return _error(
            "Repository names use letters, digits, dots, dashes and underscores.",
            errors=["repo.name"],
        )
    if not owner:
        return _error("Pick who owns the repository.", errors=["repo.owner"])
    # One repository at a time per browser: GitHub's API is slow and rate limited.
    lock = f"builder-create:{request.session.session_key}"
    if not cache.add(lock, 1, timeout=60):
        return _error("Already creating a repository. Wait a moment.", 429, "busy")
    try:
        client = github.GitHub(token)
        program = blueprint.get("program", {}).get("name") or "YSWS"
        created = client.create_repo(
            owner=owner,
            name=name,
            private=bool(repo.get("private", True)),
            description=f"{program}: a You Ship, We Ship backend",
        )
        files = render(blueprint, ysws)
        client.push_files(
            full_name=created["full_name"],
            branch=created.get("default_branch") or "main",
            files=files,
            message=f"Generate the {program} backend with the YSWS Builder",
        )
    except github.GitHubError as exc:
        return _error(exc.message, exc.status, exc.code)
    finally:
        cache.delete(lock)
    return JsonResponse(
        {
            "url": created.get("html_url"),
            "full_name": created.get("full_name"),
            "files": len(files),
        },
        status=201,
    )


# -- the page ----------------------------------------------------------------------------


@require_GET
def app_view(request, path: str = ""):
    index = settings.WEB_DIST / "index.html"
    if not index.exists():
        return HttpResponse(
            "The builder's web app isn't built. "
            "Run: cd builder/web && npm install && npm run build",
            status=503,
            content_type="text/plain",
        )
    response = HttpResponse(index.read_text())
    response["Cache-Control"] = "no-cache"
    return response


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
