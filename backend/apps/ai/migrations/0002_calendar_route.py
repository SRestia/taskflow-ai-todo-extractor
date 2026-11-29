from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("ai", "0001_initial")]
    operations = [migrations.AlterField(model_name="airun", name="route", field=models.CharField(max_length=32, choices=[("text", "Text"), ("vision", "Vision"), ("mock", "Mock"), ("calendar", "Calendar fields")]))]
