from django.db import migrations


def move_in(apps, schema_editor):
    """Decks and coin books had tables of their own."""
    using = schema_editor.connection.alias
    Bundle, Inside = (apps.get_model("bundles", name).objects.using(using) for name in ("Bundle", "Inside"))
    for deck in apps.get_model("decks", "Deck").objects.using(using).order_by("pk"):
        said = {name: getattr(deck, name) for name in ("game", "format", "format_name", "style", "colors", "note")}
        made = Bundle.create(
            collection_id=deck.collection_id, plugin="decks", kind="deck", owner_id=deck.owner_id, name=deck.name,
            place_id=deck.place_id, data={name: value for name, value in said.items() if value},
        )  # fmt: skip
        Bundle.filter(pk=made.pk).update(created_at=deck.created_at)
        for row in deck.cards.order_by("pk"):
            inside = Inside.create(bundle_id=made.pk, item_id=row.item_id, part=row.board, count=row.count)
            Inside.filter(pk=inside.pk).update(added_at=row.added_at)
    for book in apps.get_model("inventory", "SlotBook").objects.using(using).order_by("pk"):
        said = {name: getattr(book, name) for name in ("printed", "maker", "face_value", "lines", "left_out")}
        made = Bundle.create(
            collection_id=book.collection_id, plugin="coin-books", kind="book", name=book.name,
            data={name: value for name, value in said.items() if value},
        )  # fmt: skip
        Bundle.filter(pk=made.pk).update(created_at=book.created_at)


class Migration(migrations.Migration):
    dependencies = [("bundles", "0001_first"), ("decks", "0002_ask_colors"), ("inventory", "0023_picture_cut")]
    operations = [migrations.RunPython(move_in, migrations.RunPython.noop)]
