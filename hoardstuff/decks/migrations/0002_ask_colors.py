from datetime import UTC, datetime

from django.db import migrations


def ask_again(apps, schema_editor):
    """Scryfall says which colors a card has, which wasn't kept before. The oldest answers are refreshed first, a few
    at a time, so this has it asked over the next hours."""
    items = apps.get_model("inventory", "Item").objects.using(schema_editor.connection.alias)
    items.filter(source="scryfall").exclude(checked_at=None).update(checked_at=datetime(2000, 1, 1, tzinfo=UTC))


class Migration(migrations.Migration):
    dependencies = [("decks", "0001_first"), ("inventory", "0021_price_found")]
    operations = [migrations.RunPython(ask_again, migrations.RunPython.noop)]
