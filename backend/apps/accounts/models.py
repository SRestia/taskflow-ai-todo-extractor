from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class UserTimePreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="time_preference")
    timezone = models.CharField(max_length=64)
    auto_timezone = models.BooleanField(default=False)
    rest_schedule_review_required = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ImportantSender(models.Model):
    """A case-insensitive substring that marks a task's sender as important."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="important_senders")
    pattern = models.CharField(max_length=120)
    label = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint("user", Lower("pattern"), name="unique_important_sender_pattern_per_user"),
        ]

    def __str__(self) -> str:
        return self.label or self.pattern
