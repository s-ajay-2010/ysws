"""Hackatime HTTP client.

A thin ``httpx`` wrapper with hard timeouts. Every URL is built from
``HACKATIME_API_BASE``; caller-supplied values are quoted before they become
part of a path.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from django.conf import settings

from apps.program.conf import live

# Scopes needed to read a user's coding statistics.
SCOPES = ("profile", "read")


class HackatimeError(Exception):
    """A Hackatime request that could not be completed. ``code`` is client-safe."""

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class HackatimeTokens:
    access_token: str
    scope: str


@dataclass(frozen=True, slots=True)
class HackatimeStats:
    languages: dict[str, float]
    total_seconds: int | None


def _url(path: str) -> str:
    return f"{(settings.HACKATIME_API_BASE or '').rstrip('/')}{path}"


def _request(
    path: str,
    *,
    access_token: str | None = None,
    method: str = "GET",
    params: dict[str, str] | None = None,
    form: dict[str, str] | None = None,
) -> Any:
    headers = {"Accept": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    try:
        with httpx.Client(
            timeout=settings.HACKATIME_TIMEOUT_SECONDS, follow_redirects=False
        ) as client:
            response = client.request(method, _url(path), headers=headers, params=params, data=form)
    except httpx.HTTPError as exc:
        raise HackatimeError("unavailable", "Hackatime is unreachable.") from exc

    if response.status_code >= 400:
        raise HackatimeError(
            "request_failed", "Hackatime rejected the request.", response.status_code
        )
    try:
        return response.json()
    except ValueError as exc:
        raise HackatimeError("invalid_response", "Hackatime returned invalid JSON.") from exc


def authorization_url(*, redirect_uri: str, state: str, code_challenge: str | None = None) -> str:
    """Build the consent-screen URL for one link attempt."""
    if not live.HACKATIME_CLIENT_ID:
        raise HackatimeError("not_configured", "Hackatime sign-in is not configured.")
    query = {
        "client_id": live.HACKATIME_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "state": state,
    }
    if code_challenge:
        query["code_challenge"] = code_challenge
        query["code_challenge_method"] = "S256"
    return f"{_url('/oauth/authorize')}?{urlencode(query)}"


def exchange_code(*, code: str, redirect_uri: str, code_verifier: str | None) -> HackatimeTokens:
    """Swap an authorization code for an access token. Never logs the response."""
    form = {
        "client_id": live.HACKATIME_CLIENT_ID or "",
        "code": code,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    if live.HACKATIME_CLIENT_SECRET:
        form["client_secret"] = live.HACKATIME_CLIENT_SECRET
    if code_verifier:
        form["code_verifier"] = code_verifier

    data = _request("/oauth/token", method="POST", form=form)
    if not isinstance(data, dict) or not data.get("access_token"):
        raise HackatimeError("invalid_response", "Hackatime returned no access token.")
    return HackatimeTokens(
        access_token=str(data["access_token"]),
        scope=str(data.get("scope") or ""),
    )


def fetch_profile(access_token: str) -> dict[str, Any]:
    """The linked account's Hackatime profile."""
    data = _request("/api/v1/authenticated/me", access_token=access_token)
    if not isinstance(data, dict):
        raise HackatimeError("invalid_response", "Hackatime returned an invalid profile.")
    return data


@dataclass(frozen=True, slots=True)
class HackatimeProject:
    name: str
    total_seconds: int


def fetch_projects(access_token: str, *, since: date | None = None) -> list[dict[str, Any]]:
    """The linked account's Hackatime projects.

    With ``since``, only projects with time logged on or after that date are
    returned, and each project's ``total_seconds`` counts only that time.
    """
    params = {"start_date": since.isoformat()} if since else None
    data = _request("/api/v1/authenticated/projects", access_token=access_token, params=params)
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, list):
        return []
    return [project for project in projects if isinstance(project, dict)]


def list_projects(access_token: str, *, since: date | None = None) -> list[HackatimeProject]:
    """Named projects with their time, most time first."""
    projects = []
    for raw in fetch_projects(access_token, since=since):
        name, seconds = raw.get("name"), raw.get("total_seconds")
        if not isinstance(name, str) or not name.strip():
            continue
        total = int(seconds) if isinstance(seconds, (int, float)) and seconds > 0 else 0
        projects.append(HackatimeProject(name=name, total_seconds=total))
    return sorted(projects, key=lambda project: (-project.total_seconds, project.name.lower()))


def fetch_stats(
    access_token: str,
    user_id: str,
    *,
    projects: Sequence[str] | None = None,
    since: date | None = None,
) -> HackatimeStats:
    """Coding time and per-language totals for one Hackatime user.

    ``projects`` limits the totals to those Hackatime projects; ``since`` to
    time logged on or after that date.
    """
    params = {"features": "languages"}
    if projects:
        if any("," in name for name in projects):
            # The filter is comma-separated: such a name would widen it.
            raise HackatimeError("invalid_request", "A project name contains a comma.")
        params["filter_by_project"] = ",".join(projects)
    if since:
        params["start_date"] = since.isoformat()
    data = _request(
        f"/api/v1/users/{quote(user_id, safe='')}/stats",
        access_token=access_token,
        params=params,
    )
    body = data if isinstance(data, dict) else {}
    payload = body.get("data") if isinstance(body.get("data"), dict) else body

    languages: dict[str, float] = {}
    for entry in payload.get("languages") or []:
        if not isinstance(entry, dict):
            continue
        name, seconds = entry.get("name"), entry.get("total_seconds")
        if isinstance(name, str) and isinstance(seconds, (int, float)):
            languages[name] = float(seconds)

    total = payload.get("total_seconds")
    return HackatimeStats(
        languages=languages,
        total_seconds=int(total) if isinstance(total, (int, float)) else None,
    )
