from datetime import datetime, timedelta

from rest_framework import serializers
from django.utils import timezone

from apps.integrations.authorization import configured_callback, missing_configuration, safe_callback
from apps.integrations.models import SourceConnection
from apps.integrations.providers.registry import REAL_PROVIDERS
from apps.integrations.security import CredentialError


class SourceConnectionSerializer(serializers.ModelSerializer):
    provider_label = serializers.CharField(source="get_provider_display", read_only=True)
    mode_label = serializers.CharField(source="get_mode_display", read_only=True)
    config = serializers.SerializerMethodField()
    oauth_available = serializers.SerializerMethodField()
    oauth_entry_url = serializers.SerializerMethodField()
    oauth_setup = serializers.SerializerMethodField()
    sync = serializers.SerializerMethodField()
    token_expires_at = serializers.SerializerMethodField()
    sync_warning = serializers.SerializerMethodField()

    def get_sync_warning(self, obj):
        if obj.provider == "zoom":
            cursor = obj.cursors.filter(resource_type="zoom_items").first()
            if cursor and cursor.cursor_data.get("transcript_reason") == "recording_permission_or_license_required":
                return "Meeting sync is active. Zoom cloud recordings or transcripts are unavailable with this account's current permissions or plan."
            if cursor and cursor.cursor_data.get("transcript_blocked_count"):
                return "Meeting sync is active. Some Zoom transcripts could not be read with the current recording permissions."
            if cursor and cursor.cursor_data.get("transcript_status") == "unavailable":
                return "No Zoom-generated transcripts were available in the recent recording window. Meeting content has not been analyzed."
        cursor = obj.cursors.filter(resource_type="gmail_messages").first()
        gap_at = cursor.cursor_data.get("history_gap_at") if cursor else None
        try:
            recent = bool(gap_at) and timezone.now() - datetime.fromisoformat(gap_at) < timedelta(days=1)
        except (TypeError, ValueError):
            recent = False
        return "History expired. Only the recent mail window was resynced; older changes may be missing." if recent else ""

    def get_config(self, obj):
        return {key: value for key, value in obj.config.items() if key in {"label", "demo"}}

    def get_oauth_available(self, obj):
        return obj.provider in REAL_PROVIDERS

    def get_oauth_setup(self, obj):
        if obj.provider not in REAL_PROVIDERS:
            return None
        # Report only setting names, never credentials or configuration values.
        # This checks local configuration; it does not verify a provider grant.
        cache = getattr(self, "_oauth_setup_cache", {})
        if obj.provider not in cache:
            invalid = []
            try:
                missing = missing_configuration(obj.provider)
            except CredentialError:
                missing = []
                invalid.append("SOURCE_TOKEN_ENCRYPTION_KEYS")
            callback = configured_callback(obj.provider)
            if callback and safe_callback(callback) is None:
                invalid.append("SOURCE_OAUTH_REDIRECT_URI" if obj.provider == "gmail" else obj.provider.upper() + "_OAUTH_REDIRECT_URI")
            cache[obj.provider] = {"configured": not missing and not invalid, "missing_settings": missing, "invalid_settings": invalid}
            self._oauth_setup_cache = cache
        return cache[obj.provider]

    def get_oauth_entry_url(self, obj):
        if obj.provider not in REAL_PROVIDERS:
            return None
        value = configured_callback(obj.provider)
        parsed = safe_callback(value) if value else None  # Unset callbacks default to the requesting origin.
        return f"{parsed.scheme}://{parsed.netloc}/connections?setup={obj.provider}" if parsed else None

    def get_token_expires_at(self, obj):
        credential = getattr(obj, "credential", None)
        return credential.expires_at.isoformat() if credential else None

    def get_sync(self, obj):
        run = obj.sync_runs.order_by("-id").first()
        if run is None:
            return None
        return {"id": run.id, "status": run.status, "started_at": run.started_at, "finished_at": run.finished_at,
                "received_count": run.received_count, "created_count": run.created_count, "skipped_count": run.skipped_count,
                "failed_count": run.failed_count, "error_message": run.error_message, "next_retry_at": run.next_retry_at}

    class Meta:
        model = SourceConnection
        fields = [
            "id",
            "provider",
            "identity_kind",
            "account_namespace",
            "provider_account_id",
            "provider_label",
            "mode",
            "mode_label",
            "display_name",
            "status",
            "config",
            "last_sync_at",
            "last_error",
            "authorization_status",
            "oauth_available",
            "oauth_entry_url",
            "oauth_setup",
            "token_expires_at",
            "next_sync_at",
            "sync",
            "sync_warning",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
