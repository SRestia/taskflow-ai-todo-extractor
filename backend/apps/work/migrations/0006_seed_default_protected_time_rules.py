from django.conf import settings
from django.db import migrations


def seed_defaults(apps, schema_editor):
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    ProtectedTimeRule = apps.get_model("work", "ProtectedTimeRule")
    defaults = [
        {"weekday": 0, "start_time": "12:00", "end_time": "13:00", "label": "Lunch break"},
        {"weekday": 0, "start_time": "22:00", "end_time": "08:00", "label": "Sleep"},
        *[
            {"weekday": weekday, "start_time": "12:00", "end_time": "13:00", "label": "Lunch break"}
            for weekday in range(1, 6)
        ],
        {"weekday": 6, "all_day": True, "label": "Protected day"},
    ]
    for user in User.objects.all():
        if not ProtectedTimeRule.objects.filter(user=user).exists():
            ProtectedTimeRule.objects.bulk_create([ProtectedTimeRule(user=user, **values) for values in defaults])


class Migration(migrations.Migration):
    dependencies = [("work", "0005_protected_time_rules")]
    operations = [migrations.RunPython(seed_defaults, migrations.RunPython.noop)]
