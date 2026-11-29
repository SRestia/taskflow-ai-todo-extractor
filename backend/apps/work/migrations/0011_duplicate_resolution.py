import django.db.models.deletion
from django.db import migrations, models
from django.db.models.functions import Greatest, Least


def preserve_decisions(apps, schema_editor):
    Candidate = apps.get_model("work", "DuplicateCandidate")
    Task = apps.get_model("work", "Task")
    Audit = apps.get_model("audit", "AuditEvent")
    seen = {}
    for match in Candidate.objects.select_related("task", "candidate_task").order_by("id"):
        key = tuple(sorted([match.task_id, match.candidate_task_id]))
        if match.status == "kept_separate":
            match.resolved_target_id = match.task_id
        elif match.status in {"merged", "used_as_update"}:
            match.resolved_target_id = match.candidate_task_id
            if match.task.status == "dismissed" and match.candidate_task.status != "dismissed" and match.task.user_id == match.user_id == match.candidate_task.user_id:
                Task.objects.filter(pk=match.task_id).update(merged_into_id=match.candidate_task_id)
        match.save(update_fields=["resolved_target"])
        if key in seen:
            previous = seen[key]
            Audit.objects.create(user_id=match.user_id, action="duplicate_pair_migrated", entity_type="DuplicateCandidate", entity_id=str(previous.id), metadata={"removed_id": match.id, "task_id": match.task_id, "candidate_task_id": match.candidate_task_id, "status": match.status, "score": str(match.score), "reasons": match.reasons, "resolved_target_id": match.resolved_target_id})
            # Contradictory historical decisions are not silently guessed.
            if previous.status != match.status or previous.resolved_target_id != match.resolved_target_id:
                previous.status = "pending"
                previous.resolved_at = None
                previous.resolved_target_id = None
                previous.save(update_fields=["status", "resolved_at", "resolved_target"])
            match.delete()
        else:
            seen[key] = match


class Migration(migrations.Migration):
    dependencies = [("work", "0010_duplicatecandidate"), ("audit", "0001_initial")]
    operations = [
        migrations.AddField("task", "merged_into", models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.SET_NULL, related_name="merged_tasks", to="work.task")),
        migrations.AddField("duplicatecandidate", "resolved_target", models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.SET_NULL, related_name="resolved_duplicates", to="work.task")),
        migrations.AlterField("duplicatecandidate", "status", models.CharField(max_length=32, default="pending", choices=[("pending", "Pending"), ("merged", "Merged"), ("kept_separate", "Kept separate"), ("used_as_update", "Used as update"), ("superseded", "Superseded")])),
        migrations.RunPython(preserve_decisions, migrations.RunPython.noop),
        migrations.RemoveConstraint("duplicatecandidate", "unique_duplicate_task_pair"),
        migrations.AddConstraint("duplicatecandidate", models.UniqueConstraint(Least("task", "candidate_task"), Greatest("task", "candidate_task"), name="unique_unordered_duplicate_pair")),
    ]
