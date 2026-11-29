from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("work", "0007_remove_inferred_deadline_blocks")]

    operations = [
        migrations.AddField(model_name="task", name="due_date", field=models.DateField(blank=True, null=True)),
        migrations.AddField(model_name="task", name="time_interpretation", field=models.JSONField(blank=True, default=dict)),
        migrations.AddField(model_name="protectedtimerule", name="archived_at", field=models.DateTimeField(blank=True, null=True)),
    ]
