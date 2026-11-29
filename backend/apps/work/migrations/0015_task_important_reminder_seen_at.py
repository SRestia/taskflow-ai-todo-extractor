from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("work", "0014_task_is_starred")]

    operations = [
        migrations.AddField(
            model_name="task",
            name="important_reminder_seen_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
