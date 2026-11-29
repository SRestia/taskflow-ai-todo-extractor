from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("work", "0013_task_review_acknowledgement")]

    operations = [
        migrations.AddField(
            model_name="task",
            name="is_starred",
            field=models.BooleanField(default=False),
        ),
    ]
