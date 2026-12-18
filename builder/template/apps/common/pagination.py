"""Cursor pagination with a hard maximum page size."""

from __future__ import annotations

from rest_framework.pagination import CursorPagination


class DefaultCursorPagination(CursorPagination):
    """Cursor pagination so list endpoints stay stable under concurrent writes.

    Views override ``ordering`` to a real indexed field for their model.
    """

    page_size = 25
    max_page_size = 100
    page_size_query_param = "page_size"
    ordering = ("-id",)
