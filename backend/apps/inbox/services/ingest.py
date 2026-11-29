import hashlib
import json
from dataclasses import replace

from django.db import IntegrityError, transaction

from apps.accounts.services import get_planning_timezone
from apps.inbox.models import PERMALINK_MAX_LENGTH, Attachment, ProcessingStatus, RawItem
from apps.inbox.schemas import EventEnvelope
from apps.inbox.services.recovery import dispatch_import
from apps.integrations.models import SourceConnection


def content_hash_for(envelope: EventEnvelope) -> str:
    payload = json.dumps(envelope.to_content_hash_payload(), sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def fit_identifier(value: str, limit: int = 160) -> str:
    """Keep provider IDs within the column: a long ID becomes prefix~hash, so redelivery still dedupes."""
    if len(value) <= limit:
        return value
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"{value[:limit - len(digest) - 1]}~{digest}"


def fit_to_columns(envelope: EventEnvelope) -> EventEnvelope:
    """Provider fields have no length guarantee; a value over a column limit must not fail the whole sync page."""
    subject = envelope.subject if len(envelope.subject) <= 255 else envelope.subject[:254] + "…"
    permalink = envelope.permalink if len(envelope.permalink) <= PERMALINK_MAX_LENGTH else ""
    return replace(
        envelope, event_id=fit_identifier(envelope.event_id), external_id=fit_identifier(envelope.external_id),
        conversation_id=fit_identifier(envelope.conversation_id), subject=subject, permalink=permalink,
    )


def ingest_event(envelope: EventEnvelope, *, user_id: int, enqueue: bool = True) -> tuple[RawItem, bool]:
    envelope = fit_to_columns(envelope)
    should_enqueue = False
    with transaction.atomic():
        connection = SourceConnection.objects.select_for_update().get(
            id=envelope.connection_id, provider=envelope.provider, user_id=user_id, user__is_active=True,
        )
        digest = content_hash_for(envelope)
        raw_item = RawItem.objects.filter(connection=connection, event_id=envelope.event_id).first()
        if raw_item:
            return raw_item, False
        try:
            with transaction.atomic():
                raw_item = RawItem.objects.create(
                    connection=connection,
                    event_id=envelope.event_id,
                    external_id=envelope.external_id,
                    event_type=envelope.event_type,
                    conversation_id=envelope.conversation_id,
                    subject=envelope.subject,
                    text=envelope.text,
                    author=envelope.author,
                    recipients=envelope.recipients,
                    occurred_at=envelope.occurred_at,
                    permalink=envelope.permalink,
                    raw_payload={**envelope.raw_payload, "planning_timezone": get_planning_timezone(connection.user)},
                    content_hash=digest,
                    processing_status=ProcessingStatus.RECEIVED,
                )
                created = True
        except IntegrityError:
            raw_item = RawItem.objects.filter(connection=connection, event_id=envelope.event_id).first()
            if raw_item is None:
                raise
            return raw_item, False

        Attachment.objects.bulk_create(
            [
                Attachment(
                    raw_item=raw_item,
                    external_id=item.get("external_id", ""),
                    filename=item.get("filename", ""),
                    mime_type=item.get("mime_type", "application/octet-stream"),
                    size_bytes=int(item.get("size_bytes") or 0),
                    checksum=item.get("checksum", ""),
                    local_path=item.get("local_path", ""),
                    metadata=item.get("metadata", {}),
                )
                for item in envelope.attachments
            ]
        )
        raw_item.queue_pending = enqueue
        raw_item.save(update_fields=["queue_pending", "updated_at"])
        should_enqueue = enqueue
    if should_enqueue:
        dispatch_import(raw_item.id, user_id=user_id)
        raw_item.refresh_from_db()
    return raw_item, created
