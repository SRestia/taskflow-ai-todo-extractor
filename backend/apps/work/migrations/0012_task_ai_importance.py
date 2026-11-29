from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("work", "0011_duplicate_resolution")]

    operations = [migrations.AddField(
        model_name="task", name="ai_importance",
        field=models.CharField(blank=True, choices=[("", "Unspecified"), ("low", "Low"), ("urgent", "Urgent")], default="", max_length=16),
    )]
