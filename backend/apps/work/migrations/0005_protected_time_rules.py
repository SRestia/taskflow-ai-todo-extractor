from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("work", "0004_alter_task_status"),
    ]

    operations = [
        migrations.AddField(
            model_name="task",
            name="review_reasons",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.CreateModel(
            name="ProtectedTimeRule",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("weekday", models.PositiveSmallIntegerField()),
                ("start_time", models.TimeField(blank=True, null=True)),
                ("end_time", models.TimeField(blank=True, null=True)),
                ("all_day", models.BooleanField(default=False)),
                ("label", models.CharField(default="Rest", max_length=80)),
                ("timezone", models.CharField(default="Australia/Sydney", max_length=64)),
                ("enabled", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="protected_time_rules", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["weekday", "all_day", "start_time", "id"]},
        ),
        migrations.AddIndex(
            model_name="protectedtimerule",
            index=models.Index(fields=["user", "weekday", "enabled"], name="work_protec_user_id_1374e4_idx"),
        ),
    ]
