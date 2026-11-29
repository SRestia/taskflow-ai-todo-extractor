from django.db import migrations, models


def identify_legacy_connections(apps, schema_editor):
    Connection = apps.get_model("integrations", "SourceConnection")
    for connection in Connection.objects.all().iterator():
        if connection.mode == "mock" or connection.config.get("demo"):
            connection.identity_kind = "mock"
            connection.account_namespace = "taskflow:mock"
            connection.provider_account_id = "default"
            connection.save(update_fields=["identity_kind", "account_namespace", "provider_account_id"])


class Migration(migrations.Migration):
    dependencies = [("integrations", "0001_initial")]
    operations = [
        migrations.AddField("sourceconnection", "identity_kind", models.CharField(max_length=32, choices=[("mock", "Demo account"), ("provider", "Provider account"), ("placeholder", "Unverified account")], default="placeholder")),
        migrations.AddField("sourceconnection", "account_namespace", models.CharField(max_length=128, blank=True)),
        migrations.AddField("sourceconnection", "provider_account_id", models.CharField(max_length=255, blank=True)),
        migrations.RunPython(identify_legacy_connections, migrations.RunPython.noop),
        migrations.RemoveConstraint("sourceconnection", "unique_connection_per_user_provider"),
        migrations.AddConstraint("sourceconnection", models.UniqueConstraint(fields=["user", "provider", "account_namespace", "provider_account_id"], name="unique_connection_account_identity")),
        migrations.AddConstraint("sourceconnection", models.CheckConstraint(condition=~models.Q(identity_kind="provider") | ~models.Q(provider_account_id=""), name="provider_account_id_required")),
    ]
