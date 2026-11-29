from django.conf import settings
from django.contrib.auth import get_user_model

from apps.accounts.models import UserTimePreference

DEFAULT_TIMEZONE = "Australia/Sydney"


def get_planning_timezone(user) -> str:
    preference = UserTimePreference.objects.filter(user=user).first()
    return preference.timezone if preference else DEFAULT_TIMEZONE


def get_demo_user():
    User = get_user_model()
    user, created = User.objects.get_or_create(
        username=settings.DEMO_USERNAME,
        defaults={"email": "demo@example.local", "first_name": "Demo"},
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
        from apps.work.services.protected_time import ensure_default_protected_time_rules

        ensure_default_protected_time_rules(user)
    return user
