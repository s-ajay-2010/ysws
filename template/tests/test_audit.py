"""Audit log: append-only everywhere, safe metadata, honest attribution."""

from __future__ import annotations

import pytest
from django.db import connection, connections, transaction
from django.db.utils import DatabaseError
from django.test import RequestFactory

from apps.audit.models import AuditEvent, ImmutableAuditEvent
from apps.audit.services import UnsafeAuditMetadata, record_audit

is_postgres = pytest.mark.skipif(
    connections["default"].vendor != "postgresql",
    reason="database trigger only exists on PostgreSQL",
)


@pytest.mark.django_db
def test_rows_cannot_be_changed_or_deleted():
    event = record_audit("test.event", metadata={"note": "keep me"})

    event.action = "tampered"
    with pytest.raises(ImmutableAuditEvent):
        event.save()

    with pytest.raises(ImmutableAuditEvent):
        event.delete()

    with pytest.raises(ImmutableAuditEvent):
        AuditEvent.objects.all().delete()

    with pytest.raises(ImmutableAuditEvent):
        AuditEvent.objects.all().update(action="tampered")

    event.refresh_from_db()
    assert event.action == "test.event"


@is_postgres
@pytest.mark.django_db
def test_postgres_trigger_rejects_raw_sql_writes():
    event = record_audit("test.raw")
    with pytest.raises(DatabaseError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE audit_auditevent SET action = 'tampered' WHERE id = %s",
                    [event.pk],
                )
    with pytest.raises(DatabaseError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM audit_auditevent WHERE id = %s", [event.pk])

    event.refresh_from_db()
    assert event.action == "test.raw"


@pytest.mark.django_db
def test_metadata_that_looks_like_a_credential_is_rejected():
    for key in ("access_token", "client_secret", "password", "authorization", "id_token"):
        with pytest.raises(UnsafeAuditMetadata):
            record_audit("test.event", metadata={key: "value"})
    assert not AuditEvent.objects.exists()


@pytest.mark.django_db
def test_request_context_is_attributed(make_user):
    user = make_user()
    request = RequestFactory().post("/api/v1/users/1/role", REMOTE_ADDR="203.0.113.9")
    request.request_id = "abc12345-request"
    request.META["HTTP_USER_AGENT"] = "pytest-agent"

    event = record_audit("test.event", actor=user, request=request, target=user)

    assert event.actor == user
    assert event.actor_role == "user"
    assert event.request_id == "abc12345-request"
    assert event.ip_address == "203.0.113.9"
    assert event.target_type == "accounts.user"
    assert event.target_id == str(user.pk)


@pytest.mark.django_db
def test_anonymous_events_have_no_actor():
    event = record_audit("test.event")
    assert event.actor is None
    assert event.actor_role == ""
    assert event.ip_address is None
