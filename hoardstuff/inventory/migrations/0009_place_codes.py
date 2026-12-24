from django.db import migrations, models

import hoardstuff.inventory.models


def give_codes(apps, schema_editor):
    Place = apps.get_model("inventory", "Place")
    for place in Place.objects.filter(code=None).only("pk").iterator():
        Place.objects.filter(pk=place.pk).update(code=hoardstuff.inventory.models.new_code())


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0008_series"),
    ]

    operations = [
        migrations.AddField(
            model_name="place",
            name="code",
            field=models.CharField(editable=False, max_length=8, null=True),
        ),
        migrations.RunPython(give_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="place",
            name="code",
            field=models.CharField(
                default=hoardstuff.inventory.models.new_code, editable=False, max_length=8, unique=True
            ),
        ),
    ]
