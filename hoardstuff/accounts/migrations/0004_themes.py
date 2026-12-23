from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_devices"),
    ]

    operations = [
        # What was called a theme was only light or dark.
        migrations.RenameField(model_name="user", old_name="theme", new_name="mode"),
        migrations.AddField(
            model_name="user",
            name="theme",
            field=models.CharField(
                choices=[
                    ("hoardstuff", "HoardStuff"),
                    ("library", "Library"),
                    ("harbour", "Harbour"),
                    ("contrast", "High contrast"),
                ],
                default="hoardstuff",
                max_length=12,
            ),
        ),
    ]
