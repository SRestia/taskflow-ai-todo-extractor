from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("work", "0003_simplify_task_status_and_priority"),
    ]

    operations = [
        migrations.AlterField(
            model_name="task",
            name="status",
            field=models.CharField(
                choices=[
                    ("todo", "Todo"),
                    ("needs_review", "Needs review"),
                    ("completed", "Completed"),
                    ("dismissed", "Dismissed"),
                ],
                default="todo",
                max_length=32,
            ),
        ),
    ]
