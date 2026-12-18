"""Airtable integration.

Best-effort sync of YSWS data into an Airtable base. Every call is guarded by
``settings.AIRTABLE_SYNC_ENABLED`` and the configured credentials, so a missing
setup is a no-op rather than an error.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)


class AirtableError(Exception):
    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class AirtableClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_id: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.api_key = (api_key if api_key is not None else settings.AIRTABLE_API_KEY) or ""
        self.base_id = (base_id if base_id is not None else settings.AIRTABLE_BASE_ID) or ""
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.base_id)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    def _url(self, table: str) -> str:
        return f"https://api.airtable.com/v0/{self.base_id}/{table}"

    def upsert(self, table: str, records: list[dict[str, Any]], key_field: str = "id") -> int:
        if not self.configured or not records:
            return 0
        try:
            with httpx.Client(timeout=self.timeout) as http:
                response = http.patch(
                    self._url(table),
                    headers=self._headers(),
                    json={"records": records, "typecast": True},
                )
        except httpx.HTTPError as exc:
            raise AirtableError("unavailable", "Airtable is unreachable.") from exc
        if response.status_code >= 400:
            raise AirtableError(
                "request_failed", "Airtable rejected the request.", response.status_code
            )
        data = response.json() if response.content else {}
        return len(data.get("records", records))

    def sync_table(self, table: str, rows: list[dict[str, Any]]) -> int:
        if not settings.AIRTABLE_SYNC_ENABLED:
            return 0
        if not self.configured:
            logger.info("airtable sync skipped: not configured")
            return 0
        return self.upsert(table, [{"fields": row} for row in rows])


def sync_users() -> int:
    if not settings.AIRTABLE_SYNC_ENABLED:
        return 0
    from apps.accounts.models import User

    client = AirtableClient()
    rows = [
        {
            "hca_id": u.hca_id,
            "email": u.email or "",
            "display_name": u.display_name,
            "role": u.role,
            "slack_id": u.slack_id or "",
        }
        for u in User.objects.all()
    ]
    return client.sync_table("Users", rows)
