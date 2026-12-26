"""Every source of prices has a pace of its own now. Saving the page used to save the 7 that stood there."""

from django.db import migrations


def forget_the_usual(apps, schema_editor):
    settings = apps.get_model("siteconfig", "Setting").objects.using(schema_editor.connection.alias)
    settings.filter(key="price_days", value="7").delete()


class Migration(migrations.Migration):
    dependencies = [("siteconfig", "0001_initial")]
    operations = [migrations.RunPython(forget_the_usual, migrations.RunPython.noop)]
