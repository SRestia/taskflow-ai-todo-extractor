from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ai", "0003_user_ai_settings_local_download"),
    ]

    operations = [
        migrations.AddField(
            model_name="useraisettings",
            name="image_provider",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
    ]
