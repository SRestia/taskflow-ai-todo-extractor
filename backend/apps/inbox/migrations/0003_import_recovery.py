from django.db import migrations, models


def recover_unfinished(apps, schema_editor):
    RawItem = apps.get_model("inbox", "RawItem")
    RawItem.objects.filter(processing_status__in=["received", "queued", "retrying"]).update(queue_pending=True)


class Migration(migrations.Migration):
    dependencies = [("inbox", "0002_remove_rawitem_unique_raw_item_content_per_connection_and_more")]
    operations = [
        migrations.AddField("rawitem", "error_stage", models.CharField(max_length=20, blank=True)),
        migrations.AddField("rawitem", "queue_pending", models.BooleanField(default=False, db_index=True)),
        migrations.AddField("rawitem", "dispatch_attempts", models.PositiveIntegerField(default=0)),
        migrations.AddField("rawitem", "last_dispatched_at", models.DateTimeField(null=True, blank=True)),
        migrations.AddField("rawitem", "next_dispatch_at", models.DateTimeField(null=True, blank=True)),
        migrations.AddField("rawitem", "processing_token", models.UUIDField(null=True, blank=True)),
        migrations.AddField("rawitem", "processing_started_at", models.DateTimeField(null=True, blank=True)),
        migrations.RunPython(recover_unfinished, migrations.RunPython.noop),
    ]
