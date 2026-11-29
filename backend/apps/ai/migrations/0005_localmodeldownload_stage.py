from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ai", "0004_useraisettings_image_provider"),
    ]

    operations = [
        migrations.AddField(
            model_name="localmodeldownload",
            name="stage",
            field=models.CharField(blank=True, max_length=16),
        ),
    ]
