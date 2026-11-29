from django.db import migrations, models


def normalize_existing_tasks(apps, schema_editor):
    Task = apps.get_model("work", "Task")
    Task.objects.filter(status="in_progress").update(status="todo")
    Task.objects.filter(status="dismissed").update(status="completed")
    Task.objects.filter(priority="low").update(priority="normal")


class Migration(migrations.Migration):
    dependencies = [
        ("work", "0002_remove_taskevidence_unique_task_from_raw_item"),
    ]

    operations = [
        migrations.RunPython(normalize_existing_tasks, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="task",
            name="priority",
            field=models.CharField(
                choices=[("urgent", "Urgent"), ("high", "High"), ("normal", "Normal")],
                default="normal",
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="task",
            name="status",
            field=models.CharField(
                choices=[("todo", "Todo"), ("completed", "Completed")],
                default="todo",
                max_length=32,
            ),
        ),
    ]
