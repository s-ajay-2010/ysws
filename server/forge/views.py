"""The builder's JSON API and the page shell.

Everything but ``/api/config`` and the sign-in routes needs a Hack Club Auth
account, and (``BUILDER_REQUIRE_NDA``) a signed Hack Club NDA.

* ``GET  /api/config`` - who's signed in, NDA state, defaults, a CSRF token
* ``GET  /api/auth/login`` / ``callback``, ``POST /api/auth/logout``
* ``GET  /api/generations`` - backends you made; ``GET/DELETE .../<id>``
* ``GET/PUT/DELETE /api/draft`` - the blueprint you're working on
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
import re
import secrets
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseRedirect,
    JsonResponse,
)
from django.middleware.csrf import get_token
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from forge import github, hca, nda, platform_docs
from forge.blueprint import REPO_NAME_RE, merged, summary, to_ysws
from forge.models import Account, AdminEvent, AnalysisUse, Draft, Generation
from forge.render import as_zip, render

logger = logging.getLogger(__name__)
MAX_BODY = 256 * 1024
# A GitHub user or organization name (it goes into an API path).
GITHUB_LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def _site_url(request) -> str:
    """This site's address as the browser sees it (custom domain or vercel.app).

    OAuth callbacks follow the domain the visitor is on, so sign-in works on
    every domain the project serves. The host is already checked against
    ALLOWED_HOSTS; BUILDER_PUBLIC_URL is only the fallback.
    """
    try:
        return request.build_absolute_uri("/").rstrip("/")
    except Exception:  # noqa: BLE001 - DisallowedHost never reaches a view, but be safe
        return settings.BUILDER_PUBLIC_URL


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


# -- accounts -------------------------------------------------------------------------

SESSION_ACCOUNT = "account_id"


def current_account(request) -> Account | None:
    account_id = request.session.get(SESSION_ACCOUNT)
    if not account_id:
        return None
    # A banned account is signed out on its very next request.
    return Account.objects.filter(pk=account_id, is_banned=False).first()


def _nda_state(account: Account | None) -> dict:
    state = {"required": nda.required(), "signed": None, "sign_url": settings.NDA_SIGN_URL}
    if account is None or not state["required"]:
        return state
    try:
        state["signed"] = nda.has_signed(account)
    except nda.NdaUnavailable:
        state["signed"] = None
        state["unavailable"] = True
    return state


def account_required(view):
    """Signed in with Hack Club Auth, and a signed NDA when the builder asks for one."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        account = current_account(request)
        if account is None:
            return _error("Sign in with Hack Club first.", 401, "signin_required")
        if nda.required():
            try:
                signed = nda.has_signed(account)
            except nda.NdaUnavailable:
                return _error(
                    "The NDA check isn't answering right now. Try again in a minute.",
                    503,
                    "nda_unavailable",
                )
            if not signed:
                return _error(
                    "Sign the current Hack Club NDA to use the builder.", 403, "nda_required"
                )
        request.account = account
        return view(request, *args, **kwargs)

    return wrapped


def _account_json(account: Account | None) -> dict | None:
    if account is None:
        return None
    return {
        "id": account.pk,
        "name": account.name,
        "email": account.email,
        "slack_id": account.slack_id,
        "avatar_url": account.avatar_url,
        "is_admin": account.is_admin,
    }


@require_GET
def config_view(request):
    account = current_account(request)
    defaults = merged({})
    defaults["reviews"]["nda_api_base"] = settings.NDA_API_BASE
    return JsonResponse(
        {
            "account": _account_json(account),
            "nda": _nda_state(account),
            "signin_enabled": hca.enabled(),
            "dev_login": settings.BUILDER_DEV_LOGIN,
            "defaults": defaults,
            "github_enabled": github.enabled(),
            "csrf_token": get_token(request),
        }
    )


def _auth_callback_uri(request) -> str:
    base = _site_url(request)
    return f"{base}/api/auth/callback"


def _sign_in(request, account: Account) -> None:
    # Start from an empty session: nothing from whoever used this browser
    # before (above all their GitHub connection) carries over to this account.
    request.session.flush()
    request.session[SESSION_ACCOUNT] = account.pk
    Account.objects.filter(pk=account.pk).update(last_login_at=timezone.now())


@require_GET
def auth_login(request):
    if not hca.enabled():
        return _error("Hack Club sign-in isn't set up on this builder.", 503, "signin_disabled")
    verifier, challenge = hca.pkce_pair()
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    request.session["hca"] = {"state": state, "nonce": nonce, "verifier": verifier}
    try:
        url = hca.authorize_url(
            redirect_uri=_auth_callback_uri(request), state=state, nonce=nonce, challenge=challenge
        )
    except hca.AuthError as exc:
        return _error(exc.message, 503, exc.code)
    return HttpResponseRedirect(url)


@require_GET
def auth_callback(request):
    pending = request.session.pop("hca", None) or {}
    state = request.GET.get("state", "")
    if not pending or not secrets.compare_digest(pending.get("state", ""), state):
        return HttpResponseBadRequest("This sign-in link expired. Start again.")
    if request.GET.get("error") or not request.GET.get("code"):
        return HttpResponseRedirect(f"{settings.BUILDER_APP_URL}?signin=cancelled")
    try:
        claims = hca.complete(
            code=request.GET["code"],
            verifier=pending["verifier"],
            nonce=pending["nonce"],
            redirect_uri=_auth_callback_uri(request),
        )
    except hca.AuthError as exc:
        logger.warning("builder sign-in failed: %s", exc.code)
        return HttpResponseRedirect(f"{settings.BUILDER_APP_URL}?signin=failed")
    # The NDA gate looks people up by email or Slack ID, so only identifiers
    # that are proven and not already another account's are kept.
    subject = str(claims["sub"])
    email = hca.claim(claims, "email").lower()
    if claims.get("email_verified") is False:
        email = ""
    slack_id = hca.claim(claims, "slack_id")
    others = Account.objects.exclude(hca_sub=subject)
    if email and others.filter(email=email).exists():
        email = ""
    if slack_id and others.filter(slack_id=slack_id).exists():
        slack_id = ""
    account, _ = Account.objects.update_or_create(
        hca_sub=subject,
        defaults={
            "email": email,
            "name": hca.claim(claims, "name", "preferred_username"),
            "slack_id": slack_id,
            "verification_status": hca.claim(claims, "verification_status")[:32],
            "picture": hca.claim(claims, "picture")[:500],
        },
    )
    if account.is_banned:
        request.session.flush()
        return HttpResponseRedirect(f"{settings.BUILDER_APP_URL}?signin=banned")
    _sign_in(request, account)
    return HttpResponseRedirect(f"{settings.BUILDER_APP_URL}?signin=ok")


@require_POST
def auth_dev_login(request):
    """Local development only (DEBUG + BUILDER_DEV_LOGIN): a stand-in organizer."""
    if not settings.BUILDER_DEV_LOGIN:
        return _error("Not available.", 404, "not_found")
    account, _ = Account.objects.get_or_create(
        hca_sub="dev-organizer",
        defaults={"name": "Dev Organizer", "email": "dev-organizer@example.test"},
    )
    _sign_in(request, account)
    return JsonResponse({"account": _account_json(account)})


@require_POST
def auth_logout(request):
    request.session.flush()
    return JsonResponse({"account": None})


def _new_build_id() -> str:
    return secrets.token_hex(8)


def _record(request, *, kind, blueprint, ysws, files, build_id, repo=None) -> Generation:
    bp = merged(blueprint)
    return Generation.objects.create(
        account=request.account,
        build_id=build_id,
        kind=kind,
        program_name=(bp["program"]["name"] or "YSWS")[:120],
        slug=summary(blueprint)["slug"],
        repo_full_name=(repo or {}).get("full_name") or "",
        repo_url=(repo or {}).get("html_url") or "",
        files=files,
        blueprint=blueprint,
        ysws=ysws,
    )


def _generation_json(g: Generation, *, full: bool = False) -> dict:
    data = {
        "id": g.pk,
        "kind": g.kind,
        "program_name": g.program_name,
        "slug": g.slug,
        "repo_full_name": g.repo_full_name,
        "repo_url": g.repo_url,
        "files": g.files,
        "created_at": g.created_at.isoformat(),
        "review_mode": (g.ysws.get("reviews") or {}).get("mode", ""),
        "build_id": g.build_id,
    }
    if full:
        data["blueprint"] = g.blueprint
    return data


@require_GET
@account_required
def generations_view(request):
    items = request.account.generations.all()[:200]
    return JsonResponse({"generations": [_generation_json(g) for g in items]})


@account_required
def generation_view(request, pk: int):
    g = request.account.generations.filter(pk=pk).first()
    if g is None:
        return _error("Not found.", 404, "not_found")
    if request.method == "DELETE":
        g.delete()
        return JsonResponse({"deleted": True})
    if request.method != "GET":
        return _error("Method not allowed.", 405, "method")
    return JsonResponse(_generation_json(g, full=True))


@require_POST
@account_required
def validate_view(request):
    data = _body(request)
    if data is None or not isinstance(data.get("blueprint"), dict):
        return _error('Send {"blueprint": {...}} as JSON.')
    ysws, errors = to_ysws(data["blueprint"])
    return JsonResponse(
        {"ok": not errors, "errors": errors, "ysws": ysws, **summary(data["blueprint"])}
    )


@require_POST
@account_required
def download_view(request):
    _, blueprint, ysws, error = _checked(request)
    if error:
        return error
    slug = summary(blueprint)["slug"]
    build_id = _new_build_id()
    files = render(blueprint, ysws, build_id=build_id)
    _record(
        request,
        kind=Generation.Kind.ZIP,
        blueprint=blueprint,
        ysws=ysws,
        files=len(files),
        build_id=build_id,
    )
    response = HttpResponse(as_zip(files, f"{slug}-backend"), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{slug}-backend.zip"'
    return response


# -- the draft --------------------------------------------------------------------------


def _draft_json(draft: Draft | None) -> dict:
    if draft is None:
        return {"draft": None}
    return {"draft": {"blueprint": draft.blueprint, "updated_at": draft.updated_at.isoformat()}}


@account_required
def draft_view(request):
    """The account's work-in-progress blueprint, so it follows them between devices.

    ``GET`` -> ``{draft: {blueprint, updated_at} | null}``; ``DELETE`` clears it.
    ``PUT {blueprint, base}`` -> ``{draft: {updated_at}}`` saves it only if
    ``base`` is the ``updated_at`` of the copy on the server (``null`` when
    there is none). Otherwise another
    device saved in between: the answer is 409 with the server's copy, which the
    browser merges with its own and sends again.
    """
    # A tab names the account it edited under; if the browser has since signed
    # in as someone else, refuse, so one account's draft never lands in another.
    expected = request.GET.get("account")
    if expected is not None and expected != str(request.account.pk):
        return _error("Signed in as a different account; reload.", 401, "account_changed")
    if request.method == "GET":
        return JsonResponse(_draft_json(Draft.objects.filter(account=request.account).first()))
    if request.method == "DELETE":
        Draft.objects.filter(account=request.account).delete()
        return JsonResponse(_draft_json(None))
    if request.method != "PUT":
        return _error("Method not allowed.", 405, "method")
    data = _body(request)
    if data is None or not isinstance(data.get("blueprint"), dict):
        return _error('Send {"blueprint": {...}} as JSON (at most 256 KB).')
    base = data.get("base")
    if base is not None and not isinstance(base, str):
        return _error('"base" is the updated_at of the copy you started from, or null.')
    with transaction.atomic():
        current = Draft.objects.select_for_update().filter(account=request.account).first()
        if current is not None and current.updated_at.isoformat() != base:
            return JsonResponse(
                {
                    "detail": "Saved on another device in the meantime.",
                    "code": "conflict",
                    **_draft_json(current),
                },
                status=409,
            )
        draft = current or Draft(account=request.account)
        draft.blueprint = data["blueprint"]
        draft.updated_at = timezone.now()
        draft.save()
    # The browser has the blueprint it sent: answer with the new timestamp only.
    return JsonResponse({"draft": {"updated_at": draft.updated_at.isoformat()}})


# -- GitHub ----------------------------------------------------------------------------


def _callback_uri(request) -> str:
    base = _site_url(request)
    return f"{base}/api/github/callback"


@require_GET
@account_required
def github_login(request):
    if not github.enabled():
        return _error("GitHub isn't set up on this builder.", 503, "github_disabled")
    state = secrets.token_urlsafe(24)
    request.session[github.SESSION_STATE] = state
    return HttpResponseRedirect(github.authorize_url(state, _callback_uri(request)))


@require_GET
@account_required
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
@account_required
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
@account_required
def github_logout(request):
    request.session.pop(github.SESSION_TOKEN, None)
    return JsonResponse({"connected": False})


@require_POST
@account_required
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
    if not GITHUB_LOGIN_RE.match(owner):
        return _error("Pick who owns the repository.", errors=["repo.owner"])
    # One repository at a time per browser: GitHub's API is slow and rate limited.
    lock = f"builder-create:{request.session.session_key}"
    if not cache.add(lock, 1, timeout=60):
        return _error("Already creating a repository. Wait a moment.", 429, "busy")
    try:
        client = github.GitHub(token)
        # Check before creating anything, so a missing permission can't leave
        # an empty repository behind.
        if client.missing_scopes():
            request.session.pop(github.SESSION_TOKEN, None)
            return _error(
                "Reconnect GitHub: the builder also needs permission to add the CI "
                "workflow (GitHub Actions) to your repository.",
                401,
                "github_scope",
            )
        program = blueprint.get("program", {}).get("name") or "YSWS"
        build_id = _new_build_id()
        files = render(blueprint, ysws, build_id=build_id)
        created = client.create_repo(
            owner=owner,
            name=name,
            private=bool(repo.get("private", True)),
            description=f"{program}: a You Ship, We Ship backend",
        )
        try:
            client.push_files(
                full_name=created["full_name"],
                branch=created.get("default_branch") or "main",
                files=files,
                message=f"Generate the {program} backend with the YSWS Builder",
            )
        except github.GitHubError as exc:
            logger.warning(
                "github push failed after creating %s: %s", created["full_name"], exc.message
            )
            return _error(
                f"{created['full_name']} was created, but its files couldn't be added "
                f"({exc.message}). Delete it on GitHub, or pick another name, and try again.",
                exc.status,
                exc.code,
            )
    except github.GitHubError as exc:
        return _error(exc.message, exc.status, exc.code)
    finally:
        cache.delete(lock)
    _record(
        request,
        kind=Generation.Kind.GITHUB,
        blueprint=blueprint,
        ysws=ysws,
        files=len(files),
        build_id=build_id,
        repo=created,
    )
    return JsonResponse(
        {
            "url": created.get("html_url"),
            "full_name": created.get("full_name"),
            "files": len(files),
        },
        status=201,
    )


# -- builder admins ----------------------------------------------------------------------


def admin_required(view):
    """A signed-in builder admin (BUILDER_ADMINS), past the same NDA gate as everyone."""

    @account_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.account.is_admin:
            return _error("Only builder admins can see this.", 403, "admin_required")
        return view(request, *args, **kwargs)

    return wrapped


def _admin_account_json(a: Account) -> dict:
    return {
        **_account_json(a),
        "hca_sub": a.hca_sub,
        "verification_status": a.verification_status,
        "created_at": a.created_at.isoformat(),
        "last_login_at": a.last_login_at.isoformat(),
        "is_banned": a.is_banned,
        "banned_at": a.banned_at.isoformat() if a.banned_at else None,
        "ban_reason": a.ban_reason,
        "generations": getattr(a, "generation_count", None),
    }


@require_GET
@admin_required
def admin_accounts_view(request):
    """Every account, newest sign-in first, with how many backends each has built."""
    from django.db.models import Count, Q

    q = request.GET.get("q", "").strip()[:100]
    accounts = Account.objects.annotate(generation_count=Count("generations"))
    if q:
        accounts = accounts.filter(
            Q(name__icontains=q) | Q(email__icontains=q) | Q(slack_id__iexact=q) | Q(hca_sub=q)
        )
    items = accounts.order_by("-last_login_at", "-id")[:500]
    return JsonResponse({"accounts": [_admin_account_json(a) for a in items]})


@require_GET
@admin_required
def admin_account_view(request, pk: int):
    """One account, everything it has built, and its current draft's name."""
    from django.db.models import Count

    a = Account.objects.annotate(generation_count=Count("generations")).filter(pk=pk).first()
    if a is None:
        return _error("Not found.", 404, "not_found")
    draft = Draft.objects.filter(account=a).first()
    return JsonResponse(
        {
            "account": _admin_account_json(a),
            "generations": [_generation_json(g) for g in a.generations.all()[:500]],
            "draft": (
                {
                    "program_name": str(
                        ((draft.blueprint or {}).get("program") or {}).get("name") or ""
                    ),
                    "updated_at": draft.updated_at.isoformat(),
                }
                if draft
                else None
            ),
            "events": [
                {
                    "action": e.action,
                    "by": e.actor.name if e.actor else None,
                    "detail": e.detail,
                    "at": e.created_at.isoformat(),
                }
                for e in a.admin_events.select_related("actor")[:50]
            ],
        }
    )


@require_GET
@admin_required
def admin_generation_view(request, pk: int):
    """Any account's generated backend, with its blueprint and ysws.json."""
    g = Generation.objects.select_related("account").filter(pk=pk).first()
    if g is None:
        return _error("Not found.", 404, "not_found")
    return JsonResponse(
        {**_generation_json(g, full=True), "ysws": g.ysws, "account": _account_json(g.account)}
    )


@require_GET
@admin_required
def admin_build_view(request, build_id: str):
    """Look up a running backend's build id (its X-Built-With header)."""
    g = Generation.objects.select_related("account").filter(build_id=build_id[:32]).first()
    if not build_id or g is None:
        return _error("No backend was built with that id.", 404, "not_found")
    return JsonResponse({**_generation_json(g), "account": _account_json(g.account)})


@require_POST
@admin_required
def admin_ban_view(request, pk: int):
    """Ban or unban an account: ``{"banned": true, "reason": "..."}``."""
    data = _body(request)
    if data is None or not isinstance(data.get("banned"), bool):
        return _error('Send {"banned": true|false, "reason": "..."}.')
    reason = str(data.get("reason") or "").strip()[:300]
    with transaction.atomic():
        target = Account.objects.select_for_update().filter(pk=pk).first()
        if target is None:
            return _error("Not found.", 404, "not_found")
        if target.pk == request.account.pk:
            return _error("You can't ban yourself.", 400, "self")
        if target.is_admin:
            return _error("Builder admins can't be banned here.", 400, "admin")
        if data["banned"] == target.is_banned:
            return JsonResponse({"account": _admin_account_json(target)})
        target.is_banned = data["banned"]
        target.banned_at = timezone.now() if target.is_banned else None
        target.ban_reason = reason if target.is_banned else ""
        target.save(update_fields=["is_banned", "banned_at", "ban_reason"])
        AdminEvent.objects.create(
            actor=request.account,
            action="ban" if target.is_banned else "unban",
            target=target,
            detail={"reason": reason} if reason else {},
        )
    logger.info(
        "builder admin %s %s account %s",
        request.account.pk,
        "banned" if target.is_banned else "unbanned",
        target.pk,
    )
    return JsonResponse({"account": _admin_account_json(target)})


# -- the page ----------------------------------------------------------------------------


@require_GET
def app_view(request, path: str = ""):
    index = settings.WEB_DIST / "index.html"
    if not index.exists():
        return HttpResponse(
            "The builder's web app isn't built. Run: cd web && npm install && npm run build",
            status=503,
            content_type="text/plain",
        )
    response = HttpResponse(index.read_text())
    response["Cache-Control"] = "no-cache"
    return response


# -- another review platform ----------------------------------------------------------


@require_POST
@account_required
def analyze_platform_view(request):
    """``{markdown, ship_fields?}`` -> the platform analysis (see forge/platform_docs.py)."""
    if len(request.body) > 450 * 1024:
        return _error("Those docs are too large. Keep the API reference parts.", 413, "too_long")
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("markdown"), str):
        return _error('Send {"markdown": "..."} as JSON.')
    # Counted in the database: every serverless instance shares the limit, and
    # locking the account row stops parallel requests from slipping past it.
    with transaction.atomic():
        Account.objects.select_for_update().filter(pk=request.account.pk).first()
        since = timezone.now() - timedelta(hours=1)
        used = AnalysisUse.objects.filter(account=request.account, created_at__gte=since)
        if used.count() >= settings.PLATFORM_ANALYSES_PER_HOUR:
            return _error("That's a lot of analyses this hour. Try again later.", 429, "busy")
        AnalysisUse.objects.create(account=request.account)
        AnalysisUse.objects.filter(account=request.account, created_at__lt=since).delete()
    fields = data.get("ship_fields") if isinstance(data.get("ship_fields"), list) else []
    keys = [str(f.get("key")) for f in fields if isinstance(f, dict) and f.get("key")]
    try:
        analysis = platform_docs.analyze(data["markdown"], keys)
    except platform_docs.AnalysisError as exc:
        return _error(exc.message, exc.status, exc.code)
    return JsonResponse({"analysis": analysis, "model": platform_docs.model_name()})


@require_GET
def starter_preview_view(request):
    """The starter site's files, for the builder's live preview."""
    from forge.render import STARTER

    response = JsonResponse(
        {
            "html": (STARTER / "index.html").read_text(),
            "css": (STARTER / "app.css").read_text(),
            "js": (STARTER / "app.js").read_text(),
        }
    )
    response["Cache-Control"] = "public, max-age=300"
    return response


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
