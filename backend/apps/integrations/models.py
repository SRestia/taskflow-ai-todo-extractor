from django.conf import settings
from django.db import models
import uuid


class AuthorizationStatus(models.TextChoices):
    UNAUTHORIZED = "unauthorized", "Not authorized"
    AUTHORIZED = "authorized", "Authorized"
    REAUTH_REQUIRED = "reauth_required", "Reconnect required"
    REVOCATION_PENDING = "revocation_pending", "Revocation pending"
    REVOKED = "revoked", "Revoked"


class Provider(models.TextChoices):
    GMAIL = "gmail", "Gmail"
    OUTLOOK = "outlook", "Outlook"
    TEAMS = "teams", "Microsoft Teams"
    SLACK = "slack", "Slack"
    ZOOM = "zoom", "Zoom"


class ConnectionMode(models.TextChoices):
    MOCK = "mock", "Mock"
    POLLING = "polling", "Polling"
    SOCKET = "socket", "Socket"
    WEBHOOK = "webhook", "Webhook"


class ConnectionStatus(models.TextChoices):
    DISCONNECTED = "disconnected", "Disconnected"
    CONNECTED = "connected", "Connected"
    SYNCING = "syncing", "Syncing"
    ERROR = "error", "Error"


class ConnectionIdentity(models.TextChoices):
    MOCK = "mock", "Demo account"
    PROVIDER = "provider", "Provider account"
    PLACEHOLDER = "placeholder", "Unverified account"


class SyncRunStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    STARTED = "started", "Started"
    FINISHED = "finished", "Finished"
    FAILED = "failed", "Failed"


class SourceConnection(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    provider = models.CharField(max_length=32, choices=Provider.choices)
    identity_kind = models.CharField(max_length=32, choices=ConnectionIdentity.choices, default=ConnectionIdentity.PLACEHOLDER)
    account_namespace = models.CharField(max_length=128, blank=True)
    provider_account_id = models.CharField(max_length=255, blank=True)
    mode = models.CharField(max_length=32, choices=ConnectionMode.choices, default=ConnectionMode.MOCK)
    display_name = models.CharField(max_length=128)
    status = models.CharField(max_length=32, choices=ConnectionStatus.choices, default=ConnectionStatus.DISCONNECTED)
    config = models.JSONField(default=dict, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    authorization_status = models.CharField(max_length=32, choices=AuthorizationStatus.choices, default=AuthorizationStatus.UNAUTHORIZED)
    next_sync_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "provider", "account_namespace", "provider_account_id"], name="unique_connection_account_identity"),
            models.CheckConstraint(condition=~models.Q(identity_kind="provider") | ~models.Q(provider_account_id=""), name="provider_account_id_required"),
        ]
        indexes = [
            models.Index(fields=["user", "provider"]),
            models.Index(fields=["status"]),
            models.Index(fields=["mode"]),
        ]

    def __str__(self) -> str:
        return f"{self.display_name} ({self.provider})"


class SyncCursor(models.Model):
    connection = models.ForeignKey(SourceConnection, on_delete=models.CASCADE, related_name="cursors")
    resource_type = models.CharField(max_length=64)
    cursor_data = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["connection", "resource_type"], name="unique_cursor_per_connection_resource"),
        ]
        indexes = [models.Index(fields=["resource_type"])]

    def __str__(self) -> str:
        return f"{self.connection_id}:{self.resource_type}"


class SyncRun(models.Model):
    connection = models.ForeignKey(SourceConnection, on_delete=models.CASCADE, related_name="sync_runs")
    status = models.CharField(max_length=32, choices=SyncRunStatus.choices, default=SyncRunStatus.STARTED)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    received_count = models.PositiveIntegerField(default=0)
    created_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True)
    lease = models.UUIDField(null=True, blank=True)
    lease_started_at = models.DateTimeField(null=True, blank=True)
    grant_revision = models.UUIDField(null=True, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    next_retry_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["connection", "started_at"]),
            models.Index(fields=["status"]),
        ]
        constraints = [models.UniqueConstraint(fields=["connection"], condition=models.Q(status__in=["queued", "started"]), name="one_active_provider_sync")]

    def __str__(self) -> str:
        return f"SyncRun {self.id} {self.status}"


class OAuthCredential(models.Model):
    connection = models.OneToOneField(SourceConnection, on_delete=models.CASCADE, related_name="credential")
    encrypted_tokens = models.TextField()
    expires_at = models.DateTimeField()
    scopes = models.JSONField(default=list)
    revision = models.UUIDField(default=uuid.uuid4)
    updated_at = models.DateTimeField(auto_now=True)


class OAuthAttempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(SourceConnection, on_delete=models.CASCADE)
    session_digest = models.CharField(max_length=64)
    encrypted_verifier = models.TextField()
    redirect_uri = models.TextField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
