from datetime import timedelta

from django.db import migrations


def remove_inferred_deadline_blocks(apps, schema_editor):
    TimeBlock = apps.get_model("work", "TimeBlock")
    for block in TimeBlock.objects.select_related("task").all():
        task = block.task
        if task.due_at is None:
            continue
        if block.ends_at != task.due_at or block.starts_at != task.due_at - timedelta(hours=1):
            continue

        block.delete()
        reasons = [reason for reason in (task.review_reasons or []) if reason != "rest_time_conflict"]
        update_fields = []
        if reasons != (task.review_reasons or []):
            task.review_reasons = reasons
            update_fields.append("review_reasons")
        if task.status == "needs_review" and not reasons:
            task.status = "todo"
            update_fields.append("status")
        if update_fields:
            task.save(update_fields=update_fields)


class Migration(migrations.Migration):
    dependencies = [("work", "0006_seed_default_protected_time_rules")]
    operations = [migrations.RunPython(remove_inferred_deadline_blocks, migrations.RunPython.noop)]
