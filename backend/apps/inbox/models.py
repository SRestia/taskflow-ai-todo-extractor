from django.db import models

from apps.integrations.models import SourceConnection


class ProcessingStatus(models.TextChoices):
    RECEIVED = "received", "Received"
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    PROCESSED = "processed", "Processed"
    RETRYING = "retrying", "Retrying"
    FAILED = "failed", "Failed"
    IGNORED = "ignored", "Ignored"


# Outlook webLink and similar provider links are often longer than Django's default 200.
PERMALINK_MAX_LENGTH = 2048


class RawItem(models.Model):
    connection = models.ForeignKey(SourceConnection, on_delete=models.CASCADE, related_name="raw_items")
    event_id = models.CharField(max_length=160)
    external_id = models.CharField(max_length=160)
    event_type = models.CharField(max_length=80)
    conversation_id = models.CharField(max_length=160, blank=True)
    subject = models.CharField(max_length=255, blank=True)
    text = models.TextField(blank=True)
    author = models.JSONField(default=dict, blank=True)
    recipients = models.JSONField(default=list, blank=True)
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
    permalink = models.URLField(max_length=PERMALINK_MAX_LENGTH, blank=True)
    raw_payload = models.JSONField(default=dict, blank=True)
    content_hash = models.CharField(max_length=64)
    processing_status = models.CharField(
        max_length=32,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.RECEIVED,
    )
    processing_error = models.TextField(blank=True)
    error_stage = models.CharField(max_length=20, blank=True)
    queue_pending = models.BooleanField(default=False, db_index=True)
    dispatch_attempts = models.PositiveIntegerField(default=0)
    last_dispatched_at = models.DateTimeField(null=True, blank=True)
    next_dispatch_at = models.DateTimeField(null=True, blank=True)
    processing_token = models.UUIDField(null=True, blank=True)
    processing_started_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["connection", "event_id"], name="unique_raw_item_event_per_connection"),
        ]
        indexes = [
            models.Index(fields=["connection", "event_id"]),
            models.Index(fields=["connection", "content_hash"]),
            models.Index(fields=["external_id"]),
            models.Index(fields=["processing_status"]),
            models.Index(fields=["occurred_at"]),
        ]

    def __str__(self) -> str:
        return self.subject or self.event_id


class Attachment(models.Model):
    raw_item = models.ForeignKey(RawItem, on_delete=models.CASCADE, related_name="attachments")
    external_id = models.CharField(max_length=160, blank=True)
    filename = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120)
    size_bytes = models.PositiveIntegerField(default=0)
    checksum = models.CharField(max_length=128, blank=True)
    local_path = models.CharField(max_length=500, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["raw_item", "external_id"]),
            models.Index(fields=["mime_type"]),
        ]

    def __str__(self) -> str:
        return self.filename
