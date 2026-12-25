"""Sign-in, sign-out and account API.

The OAuth endpoints are plain Django views (they answer with redirects); the
account endpoints are DRF views so the schema, pagination and permission
messages stay consistent with the rest of the API.
"""

from __future__ import annotations

import logging
import secrets
import time
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import login, logout
from django.db import IntegrityError
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.generics import ListAPIView, RetrieveUpdateAPIView
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import oauth
from apps.accounts.models import User, UserRole
from apps.accounts.permissions import IsActiveUser, IsAdminRole, IsSelfOrAdmin
from apps.accounts.roles import (
    CannotChangeOwnRole,
    TooFewReviewers,
    ban_user,
    set_role,
    unban_user,
)
from apps.accounts.serializers import BanSerializer, RoleChangeSerializer, UserSerializer
from apps.accounts.services import grant_listed_reviewer, sync_user_from_claims
from apps.audit.services import (
    ACCOUNT_UPDATED,
    AUTH_LOGIN_FAILED,
    AUTH_LOGIN_SUCCEEDED,
    AUTH_LOGOUT,
    AUTH_SIGNUP_BLOCKED,
    record_audit,
    try_record_audit,
)
from apps.common.ratelimit import ScopedRateThrottle, rate_limit
from apps.program.conf import live
from apps.program.services import claim_admin_if_unlocked

logger = logging.getLogger(__name__)

# Single-use values, stored server side for the length of one sign-in.
SESSION_STATE = "auth.state"
SESSION_NONCE = "auth.nonce"
SESSION_VERIFIER = "auth.verifier"
SESSION_NEXT = "auth.next"
SESSION_STARTED_AT = "auth.started_at"

_BACKEND = "apps.accounts.backends.HackClubAuthBackend"


# ---------------------------------------------------------------------------
# OAuth endpoints
# ---------------------------------------------------------------------------
def _safe_next(request: HttpRequest, candidate: str | None) -> str | None:
    """Return ``candidate`` only when it is a same-host redirect target."""
    if not candidate:
        return None
    candidate = candidate.strip()
    # The organizer's own frontend (setup > Your frontend) may be on another host.
    frontend_hosts = {urlsplit(origin).netloc for origin in live.FRONTEND_ORIGINS}
    if url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host(), *frontend_hosts},
        require_https=request.is_secure(),
    ):
        return candidate
    return None


def _error(code: str, message: str, status_code: int) -> JsonResponse:
    return JsonResponse({"detail": message, "code": code}, status=status_code)


def _fail(request: HttpRequest, code: str, message: str, status_code: int) -> JsonResponse:
    try_record_audit(
        AUTH_LOGIN_FAILED,
        request=request,
        metadata={"reason": code},
    )
    return _error(code, message, status_code)


@require_GET
@rate_limit("auth_login")
def login_view(request: HttpRequest) -> HttpResponse:
    """Start a sign-in: mint state/nonce/PKCE and redirect to Hack Club Auth."""
    next_path = _safe_next(request, request.GET.get("next")) or live.AUTH_POST_LOGIN_REDIRECT

    try:
        verifier, challenge = oauth.generate_pkce_pair()
        state = oauth.generate_state()
        nonce = oauth.generate_nonce()
        authorization_url = oauth.build_authorization_url(
            state=state, nonce=nonce, code_challenge=challenge
        )
    except oauth.OIDCError as exc:
        code = 503 if exc.code == "provider_unavailable" else 500
        return _fail(request, exc.code, exc.message, code)

    request.session[SESSION_STATE] = state
    request.session[SESSION_NONCE] = nonce
    request.session[SESSION_VERIFIER] = verifier
    request.session[SESSION_NEXT] = next_path
    request.session[SESSION_STARTED_AT] = int(time.time())
    return HttpResponseRedirect(authorization_url)


@require_GET
@rate_limit("auth_callback")
def callback_view(request: HttpRequest) -> HttpResponse:
    """Finish a sign-in: verify state/nonce, the ID token, then open a session."""
    state = request.GET.get("state", "")
    expected_state = request.session.pop(SESSION_STATE, "")
    nonce = request.session.pop(SESSION_NONCE, "")
    verifier = request.session.pop(SESSION_VERIFIER, "")
    next_path = _safe_next(request, request.session.pop(SESSION_NEXT, None)) or (
        live.AUTH_POST_LOGIN_REDIRECT
    )
    started_at = request.session.pop(SESSION_STARTED_AT, None)

    if request.GET.get("error"):
        # The provider refused before any token existed; never echo its text.
        return _fail(
            request,
            "provider_error",
            "Hack Club Auth refused the sign-in. Please try again.",
            400,
        )

    if not expected_state or not state or not secrets.compare_digest(expected_state, state):
        return _fail(
            request,
            "invalid_state",
            "This sign-in link is invalid or has expired. Please start again.",
            400,
        )

    if started_at and int(time.time()) - int(started_at) > settings.AUTH_STATE_TTL_SECONDS:
        return _fail(
            request,
            "state_expired",
            "This sign-in took too long. Please start again.",
            400,
        )

    code = request.GET.get("code", "")
    if not code:
        return _fail(request, "missing_code", "Hack Club Auth did not return a code.", 400)

    try:
        claims = oauth.authenticate_code(code=code, code_verifier=verifier, nonce=nonce)
    except oauth.OIDCError as exc:
        status_code = 503 if exc.code == "provider_unavailable" else 400
        return _fail(request, exc.code, exc.message, status_code)

    if not live.ALLOW_SIGNUPS and not User.objects.filter(hca_id=claims["sub"]).exists():
        try_record_audit(
            AUTH_SIGNUP_BLOCKED, request=request, metadata={"reason": "signups_closed"}
        )
        return _error(
            "signup_disabled",
            "Sign-ups are closed right now. Existing accounts can still sign in.",
            status.HTTP_403_FORBIDDEN,
        )

    try:
        user, created = sync_user_from_claims(claims, request=request)
    except IntegrityError:
        # Two tabs racing the very first sign-in: the other one created the row.
        user = User.objects.get(hca_id=claims["sub"])
        created = False

    if not user.is_active:
        return _fail(request, "account_disabled", "This account has been disabled.", 403)
    if user.is_banned:
        return _fail(request, "account_banned", "This account has been banned.", 403)
    grant_listed_reviewer(user, request=request)

    login(request, user, backend=_BACKEND)
    # login() rotates for a different user; rotate again so a session key that
    # existed before this sign-in can never be reused.
    request.session.cycle_key()
    request.session["auth_at"] = int(time.time())
    # First run: whoever signs in from the browser that unlocked setup becomes admin.
    claim_admin_if_unlocked(request, user)

    record_audit(
        AUTH_LOGIN_SUCCEEDED,
        actor=user,
        request=request,
        metadata={"new_account": created},
    )
    return HttpResponseRedirect(next_path)


@require_POST
@rate_limit("auth_logout")
def logout_view(request: HttpRequest) -> HttpResponse:
    """Sign out. CSRF is enforced by the middleware; the session is flushed."""
    if request.user.is_authenticated:
        record_audit(AUTH_LOGOUT, actor=request.user, request=request)
    logout(request)
    return HttpResponse(status=204)


# ---------------------------------------------------------------------------
# Account API
# ---------------------------------------------------------------------------
class ProfileInfoView(APIView):
    """Combined profile information for the signed-in user."""

    permission_classes = [IsAuthenticated, IsActiveUser]

    @extend_schema(responses=UserSerializer)
    def get(self, request: Request) -> Response:
        user = request.user
        from django.db.models import Sum

        from apps.ledger.models import LedgerEntry

        balance = LedgerEntry.objects.filter(user=user).aggregate(total=Sum("amount"))["total"] or 0
        from apps.projects.models import Project

        data = UserSerializer(user).data
        data["balance"] = int(balance)
        data["project_count"] = Project.objects.filter(user=user).count()
        return Response(data)


class MeView(APIView):
    """The signed-in user's own account."""

    permission_classes = [IsAuthenticated, IsActiveUser]

    def get_throttles(self):
        if self.request.method in SAFE_METHODS:
            return []
        throttle = ScopedRateThrottle()
        throttle.scope = "me_write"
        return [throttle]

    @extend_schema(responses=UserSerializer)
    def get(self, request: Request) -> Response:
        return Response(UserSerializer(request.user).data)

    @extend_schema(request=UserSerializer, responses=UserSerializer)
    def patch(self, request: Request) -> Response:
        serializer = UserSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        record_audit(
            ACCOUNT_UPDATED,
            actor=request.user,
            request=request,
            target=request.user,
            metadata={"fields": sorted(serializer.validated_data)},
        )
        return Response(serializer.data)


class UserDetailView(RetrieveUpdateAPIView):
    """Read one account, or edit its display name.

    Reads are scoped: a participant only ever resolves their own row, so anyone
    else's id is a 404 (their existence is not disclosed). Writes resolve the
    real row first and then check object permissions, so writing to someone
    else's account is an explicit 403 rather than a misleading 404.
    """

    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, IsActiveUser]

    def get_queryset(self):
        # Other accounts (with their email and Slack ID) are for admins only;
        # reviewers see makers through the NDA-gated review API instead.
        user = self.request.user
        if getattr(user, "is_admin_role", False):
            return User.objects.all()
        return User.objects.filter(pk=user.pk)

    def get_permissions(self):
        permissions = [IsAuthenticated(), IsActiveUser()]
        if self.request.method not in SAFE_METHODS:
            permissions.append(IsSelfOrAdmin())
        return permissions

    def get_object(self):
        if self.request.method in SAFE_METHODS:
            return super().get_object()
        obj = get_object_or_404(User, pk=self.kwargs["pk"])
        self.check_object_permissions(self.request, obj)
        return obj

    def perform_update(self, serializer):
        serializer.save()
        record_audit(
            ACCOUNT_UPDATED,
            actor=self.request.user,
            request=self.request,
            target=serializer.instance,
            metadata={"fields": sorted(serializer.validated_data)},
        )


class UserListView(ListAPIView):
    """Admin directory (emails and Slack IDs of every account), cursor paginated."""

    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, IsActiveUser, IsAdminRole]
    throttle_classes = [ScopedRateThrottle]
    rate_limit_scope = "user_list"

    def get_queryset(self):
        queryset = User.objects.all().order_by("-id")
        role = self.request.query_params.get("role")
        if role in UserRole.values:
            queryset = queryset.filter(role=role)
        banned = self.request.query_params.get("banned")
        if banned in {"true", "false"}:
            queryset = queryset.filter(is_banned=banned == "true")
        search = (self.request.query_params.get("q") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(display_name__icontains=search) | Q(email__icontains=search)
            )
        return queryset


class RoleChangeView(APIView):
    """Change a user's role (admin only, audited, self-change refused)."""

    permission_classes = [IsAdminRole]

    @extend_schema(request=RoleChangeSerializer, responses=UserSerializer)
    def post(self, request: Request, pk: int) -> Response:
        serializer = RoleChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = get_object_or_404(User, pk=pk)
        try:
            updated = set_role(
                actor=request.user,
                target=target,
                role=serializer.validated_data["role"],
                reason=serializer.validated_data.get("reason", ""),
                request=request,
            )
        except CannotChangeOwnRole as exc:
            return Response(
                {"detail": str(exc), "code": "cannot_change_own_role"},
                status=status.HTTP_409_CONFLICT,
            )
        except TooFewReviewers as exc:
            return Response(
                {"detail": str(exc), "code": "too_few_reviewers"},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(UserSerializer(updated).data)


class UserBanView(APIView):
    permission_classes = [IsAdminRole]

    @extend_schema(request=BanSerializer, responses=UserSerializer)
    def post(self, request: Request, pk: int) -> Response:
        serializer = BanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = get_object_or_404(User, pk=pk)
        updated = ban_user(
            actor=request.user,
            target=target,
            reason=serializer.validated_data["reason"],
            request=request,
        )
        return Response(UserSerializer(updated).data)


class UserUnbanView(APIView):
    permission_classes = [IsAdminRole]

    @extend_schema(request=None, responses=UserSerializer)
    def post(self, request: Request, pk: int) -> Response:
        target = get_object_or_404(User, pk=pk)
        updated = unban_user(actor=request.user, target=target, request=request)
        return Response(UserSerializer(updated).data)


class ImpersonateView(APIView):
    """Admin: sign in as a participant, remembering the original admin.

    Only plain participants can be impersonated. Taking over another admin or a
    superuser would let an admin act with privileges they don't hold, or get
    round the rules that stop an admin acting on their own account (role,
    balance, fulfilling or refunding their own orders).
    """

    permission_classes = [IsAdminRole]

    def post(self, request: Request, pk: int) -> Response:
        target = get_object_or_404(User, pk=pk)
        if target.pk == request.user.pk:
            return Response(
                {"detail": "Cannot impersonate yourself.", "code": "self_impersonation"}, status=400
            )
        # Reviewers are refused too: while impersonating, the review pipeline
        # would judge the admin as that reviewer, so an admin could review (and
        # pay out) their own project under other people's names.
        if target.is_admin_role or target.is_staff or target.can_review:
            return Response(
                {
                    "detail": "Admins can only impersonate participants.",
                    "code": "impersonation_forbidden",
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        admin = request.user
        login(request, target, backend=_BACKEND)
        # login() flushes the session when switching users, so stash the
        # original admin id afterwards.
        request.session["impersonator_id"] = admin.pk
        request.session["auth_at"] = int(time.time())
        try_record_audit(
            ACCOUNT_UPDATED,
            actor=admin,
            request=request,
            target=target,
            metadata={"action": "impersonate_start"},
        )
        return Response(UserSerializer(target).data)


class ImpersonateStopView(APIView):
    """Admin: end impersonation and return to the original admin account."""

    permission_classes = [IsAuthenticated, IsActiveUser]

    def post(self, request: Request) -> Response:
        original_id = request.session.pop("impersonator_id", None)
        if not original_id:
            return Response(
                {"detail": "Not impersonating.", "code": "not_impersonating"}, status=400
            )
        original = get_object_or_404(User, pk=original_id)
        impersonated = request.user
        if not (original.can_access and original.is_admin_role):
            # The admin lost access mid-impersonation: end the session rather
            # than signing anyone back in.
            logout(request)
            return Response(
                {"detail": "This account is banned or disabled.", "code": "account_disabled"},
                status=status.HTTP_403_FORBIDDEN,
            )
        login(request, original, backend=_BACKEND)
        request.session["auth_at"] = int(time.time())
        try_record_audit(
            ACCOUNT_UPDATED,
            actor=original,
            request=request,
            target=impersonated,
            metadata={"action": "impersonate_stop"},
        )
        return Response(UserSerializer(original).data)


__all__ = [
    "ImpersonateStopView",
    "ImpersonateView",
    "MeView",
    "ProfileInfoView",
    "RoleChangeView",
    "UserBanView",
    "UserDetailView",
    "UserListView",
    "UserUnbanView",
    "callback_view",
    "login_view",
    "logout_view",
]
