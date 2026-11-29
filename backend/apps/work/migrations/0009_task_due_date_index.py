from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("work", "0008_task_date_and_rule_archive")]

    operations = [
        migrations.AddIndex(model_name="task", index=models.Index(fields=["due_date"], name="work_task_due_date_idx")),
    ]
