from django.db import migrations, models


def none_for_empty(apps, schema_editor):
    apps.get_model("accounts", "User").objects.filter(email="").update(email=None)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0004_themes"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="new_email",
            field=models.EmailField(blank=True, default="", editable=False, max_length=254),
        ),
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(
                blank=True, editable=False, max_length=254, null=True, verbose_name="email address"
            ),
        ),
        migrations.RunPython(none_for_empty, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(
                blank=True, editable=False, max_length=254, null=True, unique=True, verbose_name="email address"
            ),
        ),
    ]
