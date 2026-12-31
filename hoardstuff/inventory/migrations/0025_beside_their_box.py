from django.db import migrations
from django.db.models import F


def put_things_beside_their_box(apps, schema_editor):
    """A box could move to another collection while something of it was in the bin. Undo then brought that back into the
    box, but in the collection where the box had been."""
    items = apps.get_model("inventory", "Item").objects.using(schema_editor.connection.alias)
    here = items.filter(binned_at=None, gone="", box__binned_at=None, box__gone="")
    # A list first: MariaDB can't change a table by a condition that reads it.
    for pk, collection in list(
        here.exclude(collection=F("box__collection")).order_by("pk").values_list("pk", "box__collection")
    ):
        items.filter(pk=pk).update(collection_id=collection)


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0024_books_moved"),
    ]

    operations = [migrations.RunPython(put_things_beside_their_box, migrations.RunPython.noop)]
