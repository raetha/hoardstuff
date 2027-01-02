from django.db import migrations


def split(apps, schema_editor):
    """The books of stamps were kept by the plugin for coins, and have one of their own now."""
    Bundle = apps.get_model("bundles", "Bundle").objects.using(schema_editor.connection.alias)
    Bundle.filter(plugin="coin-books", collection__type__lookup="stamps").update(plugin="stamp-books")


class Migration(migrations.Migration):
    dependencies = [("bundles", "0002_move_in"), ("inventory", "0025_beside_their_box")]
    operations = [migrations.RunPython(split, migrations.RunPython.noop)]
