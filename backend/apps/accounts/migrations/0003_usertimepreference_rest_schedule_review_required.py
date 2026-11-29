from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_usertimepreference_auto_timezone"),
    ]

    operations = [
        migrations.AddField(
            model_name="usertimepreference",
            name="rest_schedule_review_required",
            field=models.BooleanField(default=False),
        ),
    ]
