import re

from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers

from apps.accounts.models import ImportantSender

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class ImportantSenderSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImportantSender
        fields = ["id", "pattern", "label", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_pattern(self, value):
        value = value.strip()
        if not value or len(value) > 120:
            raise serializers.ValidationError("Enter 1 to 120 characters.")
        if _CONTROL_CHARS.search(value):
            raise serializers.ValidationError("The pattern must not contain control characters.")
        return value

    def validate_label(self, value):
        value = value.strip()
        if len(value) > 40:
            raise serializers.ValidationError("The label must be at most 40 characters.")
        if _CONTROL_CHARS.search(value):
            raise serializers.ValidationError("The label must not contain control characters.")
        return value


class RegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)
    password_confirm = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)

    class Meta:
        model = get_user_model()
        fields = ["username", "password", "password_confirm"]

    def validate(self, attrs):
        if attrs["password"] != attrs.pop("password_confirm"):
            raise serializers.ValidationError({"password_confirm": "Passwords do not match."})
        user = get_user_model()(username=attrs["username"])
        try:
            password_validation.validate_password(attrs["password"], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs

    def create(self, validated_data):
        try:
            with transaction.atomic():
                return get_user_model().objects.create_user(**validated_data)
        except IntegrityError:
            raise serializers.ValidationError({"username": "This username is already in use."})


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)
