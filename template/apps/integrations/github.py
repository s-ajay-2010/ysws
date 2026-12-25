"""GitHub client.

Only the GitHub REST API is ever contacted. Repository URLs supplied by users
are validated and reduced to ``(owner, repo)`` before a request is built, so a
malformed URL cannot make the backend call anywhere else, and a redirect is
never followed.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

import httpx
from django.conf import settings

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_GITHUB_HOSTS = frozenset({"github.com", "www.github.com"})


class GitHubError(Exception):
    """A GitHub request that could not be completed. ``code`` is client-safe."""

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class RepoRef:
    owner: str
    repo: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"


def parse_repo_url(value: str) -> RepoRef:
    """Reduce a github.com repository URL to its owner and repository."""
    try:
        parsed = urlparse((value or "").strip())
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as exc:
        raise GitHubError("invalid_url", "Invalid repository URL.") from exc

    if parsed.scheme not in ("https", "http"):
        raise GitHubError("invalid_url", "Repository URL must use http or https.")
    if host not in _GITHUB_HOSTS:
        raise GitHubError("invalid_url", "Only github.com repositories are allowed.")
    if parsed.username or parsed.password:
        raise GitHubError("invalid_url", "Repository URL must not contain credentials.")
    if port not in (None, 80, 443):
        raise GitHubError("invalid_url", "Repository URL must not specify a port.")

    segments = [segment for segment in parsed.path.split("/") if segment]
    if len(segments) < 2:
        raise GitHubError("invalid_url", "Repository URL must include an owner and a repository.")
    owner, repo = segments[0], segments[1]
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not _OWNER_RE.match(owner) or repo in (".", "..") or not _REPO_RE.match(repo):
        raise GitHubError("invalid_url", "Invalid owner or repository name.")
    return RepoRef(owner=owner, repo=repo)


@lru_cache(maxsize=8)
def _assert_public_host(host: str) -> None:
    """Refuse an API host that resolves to a non-public address."""
    try:
        addresses = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise GitHubError("unavailable", "Could not resolve the GitHub API host.") from exc
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address[4][0])
        except ValueError:
            continue
        if not ip.is_global:
            raise GitHubError("ssrf_blocked", "Refusing to contact a non-public address.")


class GitHubClient:
    def __init__(self, token: str | None = None) -> None:
        self.token = (token or settings.GITHUB_TOKEN or "").strip() or None

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _get(self, path: str, *, params: dict[str, str] | None = None) -> Any:
        base = (settings.GITHUB_API_BASE or "").rstrip("/")
        host = (urlparse(base).hostname or "").lower()
        if not host:
            raise GitHubError("misconfigured", "GITHUB_API_BASE is not a valid URL.")
        _assert_public_host(host)

        try:
            with httpx.Client(
                timeout=settings.GITHUB_TIMEOUT_SECONDS, follow_redirects=False
            ) as http:
                response = http.get(f"{base}{path}", headers=self._headers(), params=params)
        except httpx.HTTPError as exc:
            raise GitHubError("unavailable", "GitHub is unreachable.") from exc

        if response.status_code == 404:
            raise GitHubError("not_found", "Repository not found.", 404)
        if response.status_code == 403:
            raise GitHubError("forbidden", "GitHub access forbidden.", 403)
        if 300 <= response.status_code < 400:
            raise GitHubError("redirect", "Unexpected redirect from GitHub.", response.status_code)
        if response.status_code >= 400:
            raise GitHubError(
                "request_failed", "GitHub rejected the request.", response.status_code
            )

        try:
            return response.json()
        except ValueError as exc:
            raise GitHubError("invalid_response", "GitHub returned invalid JSON.") from exc

    def require_public(self, ref: RepoRef) -> None:
        """Refuse a repository unless GitHub says it is public.

        The operator's token may be able to read private repositories; a
        participant naming one must learn nothing more than about a missing one.
        """
        data = self._get(f"/repos/{ref.slug}")
        if not isinstance(data, dict) or data.get("private", True) is not False:
            raise GitHubError("not_found", "Repository not found.", 404)

    def get_languages(self, ref: RepoRef) -> dict[str, int]:
        """Byte counts per language, as GitHub computes them."""
        data = self._get(f"/repos/{ref.slug}/languages")
        if not isinstance(data, dict):
            return {}
        return {
            str(name): int(size) for name, size in data.items() if isinstance(size, (int, float))
        }

    def get_tree(self, ref: RepoRef) -> list[str]:
        """Every file path in the repository at ``HEAD``."""
        data = self._get(f"/repos/{ref.slug}/git/trees/HEAD", params={"recursive": "1"})
        tree = data.get("tree") if isinstance(data, dict) else None
        if not isinstance(tree, list):
            return []
        return [
            str(item["path"])
            for item in tree
            if isinstance(item, dict) and item.get("type") == "blob" and item.get("path")
        ]
