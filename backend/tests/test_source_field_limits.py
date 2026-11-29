from datetime import datetime, timezone

import pytest
from django.contrib.auth import get_user_model

from apps.inbox.models import RawItem
from apps.inbox.schemas import EventEnvelope
from apps.inbox.services.ingest import ingest_event
from apps.integrations.models import ConnectionStatus, SourceConnection


def envelope(connection, **overrides):
    values = dict(
        event_id="outlook:message:" + "A" * 200, provider="outlook", connection_id=connection.id, event_type="email",
        external_id="A" * 200, conversation_id="C" * 200, occurred_at=datetime(2026, 10, 6, 1, tzinfo=timezone.utc),
        author={"name": "Sender", "email": "sender@example.com"}, recipients=[], subject="Very long subject " * 30,
        text="Please send the report by Friday.", permalink="https://outlook.live.com/owa/?ItemID=" + "B" * 600 + "&viewmodel=ReadMessageItem",
    )
    values.update(overrides)
    return EventEnvelope(**values)


@pytest.fixture
def connection(db):
    user = get_user_model().objects.create_user("limits", password="unused-test-password")
    return SourceConnection.objects.create(user=user, provider="outlook", identity_kind="provider", account_namespace="microsoft",
                                           provider_account_id="limits", display_name="limits@example.com", status=ConnectionStatus.CONNECTED)


@pytest.mark.django_db
def test_overlong_provider_fields_are_stored_without_breaking_the_sync(connection):
    first = envelope(connection)
    item, created = ingest_event(first, user_id=connection.user_id, enqueue=False)
    assert created
    item.refresh_from_db()
    assert len(item.event_id) <= 160 and len(item.external_id) <= 160 and len(item.conversation_id) <= 160
    assert len(item.subject) <= 255 and item.subject.startswith("Very long subject")
    assert item.permalink == first.permalink  # long Outlook links are kept whole

    # Redelivery of the same long ID is still recognised as the same message.
    again, created_again = ingest_event(envelope(connection), user_id=connection.user_id, enqueue=False)
    assert not created_again and again.pk == item.pk
    # Two long IDs that share a prefix stay distinct.
    other, created_other = ingest_event(envelope(connection, event_id="outlook:message:" + "A" * 199 + "Z"), user_id=connection.user_id, enqueue=False)
    assert created_other and other.pk != item.pk
    assert RawItem.objects.filter(connection=connection).count() == 2
