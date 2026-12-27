from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("bundles", "0002_move_in"), ("decks", "0002_ask_colors")]
    operations = [migrations.DeleteModel("DeckCard"), migrations.DeleteModel("Deck")]
