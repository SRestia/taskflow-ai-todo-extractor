from rest_framework import serializers
from apps.integrations.models import ConnectionIdentity, SourceConnection


class TextImportSerializer(serializers.Serializer):
    source_type = serializers.ChoiceField(
        choices=["email", "chat", "meeting", "gmail", "outlook", "teams", "slack"],
        default="email",
    )
    subject = serializers.CharField(allow_blank=True, required=False, default="", max_length=255)
    content = serializers.CharField(allow_blank=False, trim_whitespace=True, max_length=100000)
    request_id = serializers.UUIDField(required=False)
    content_format = serializers.ChoiceField(choices=["text", "icalendar"], default="text")
    author = serializers.DictField(required=False, default=dict)
    occurred_at = serializers.DateTimeField(required=False)


class MockEventEnvelopeSerializer(serializers.Serializer):
    event_id = serializers.CharField()
    provider = serializers.ChoiceField(choices=["gmail", "outlook", "teams", "slack", "zoom"])
    connection_id = serializers.IntegerField()
    event_type = serializers.CharField()
    external_id = serializers.CharField()
    conversation_id = serializers.CharField(required=False, allow_blank=True)
    occurred_at = serializers.DateTimeField()
    author = serializers.DictField()
    recipients = serializers.ListField(child=serializers.DictField())
    subject = serializers.CharField(allow_blank=True, required=False)
    text = serializers.CharField(allow_blank=True, required=False)
    attachments = serializers.ListField(child=serializers.DictField(), required=False)
    permalink = serializers.CharField(allow_blank=True, required=False)
    raw_payload = serializers.DictField(required=False)

    def validate(self, attrs):
        user = self.context["request"].user
        if not SourceConnection.objects.filter(
            pk=attrs["connection_id"], provider=attrs["provider"], user=user
        ).exists():
            raise serializers.ValidationError({"connection_id": "Choose a connection belonging to your account."})
        if SourceConnection.objects.filter(pk=attrs["connection_id"], identity_kind=ConnectionIdentity.PROVIDER).exists():
            raise serializers.ValidationError({"connection_id": "Provider accounts cannot receive demo events."})
        if any(item.get("local_path") for item in attrs.get("attachments", [])):
            raise serializers.ValidationError({"attachments": "Server file paths cannot be submitted through this API."})
        return attrs
