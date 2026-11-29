from django.conf import settings
from django.db import models

from apps.inbox.models import RawItem


class AIRoute(models.TextChoices):
    TEXT = "text", "Text"
    VISION = "vision", "Vision"
    MOCK = "mock", "Mock"
    CALENDAR = "calendar", "Calendar fields"


class AIRunStatus(models.TextChoices):
    STARTED = "started", "Started"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class AIRun(models.Model):
    raw_item = models.ForeignKey(RawItem, on_delete=models.CASCADE, related_name="ai_runs")
    provider = models.CharField(max_length=80)
    model = models.CharField(max_length=120)
    route = models.CharField(max_length=32, choices=AIRoute.choices)
    status = models.CharField(max_length=32, choices=AIRunStatus.choices, default=AIRunStatus.STARTED)
    input_summary = models.CharField(max_length=255, blank=True)
    structured_output = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["raw_item", "created_at"]),
            models.Index(fields=["provider", "model"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self) -> str:
        return f"{self.provider}/{self.model} {self.status}"


class UserAISettings(models.Model):
    """A user's extraction engine. Keys are sealed per user and provider; see apps.ai.engine."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_settings")
    provider = models.CharField(max_length=32)
    # Who reads image attachments: "" = the text engine itself, "off", or another API provider.
    image_provider = models.CharField(max_length=32, blank=True, default="")
    model_choices = models.JSONField(default=dict, blank=True)
    sealed_keys = models.JSONField(default=dict, blank=True)
    key_hints = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class DownloadStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Downloading"
    SUCCEEDED = "succeeded", "Downloaded"
    FAILED = "failed", "Failed"


class LocalModelDownload(models.Model):
    """Progress of installing an optional local add-on, the local model or local OCR (one row per add-on)."""

    model = models.CharField(max_length=120, unique=True)
    status = models.CharField(max_length=16, choices=DownloadStatus.choices, default=DownloadStatus.QUEUED)
    completed_bytes = models.BigIntegerField(default=0)
    total_bytes = models.BigIntegerField(default=0)
    message = models.CharField(max_length=255, blank=True)
    stage = models.CharField(max_length=16, blank=True)  # The local OCR add-on's install step; see apps.ai.ocr_addon.
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
