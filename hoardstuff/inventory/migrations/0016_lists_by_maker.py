from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0015_coin_books"),
    ]

    # The new constraint comes first: MariaDB needs one that starts with the collection at all times.
    operations = [
        migrations.AddField(
            model_name="series",
            name="by",
            field=models.CharField(blank=True, default="", max_length=10),
        ),
        migrations.AddConstraint(
            model_name="series",
            constraint=models.UniqueConstraint(fields=("collection", "by", "series_key"), name="one_list_each"),
        ),
        migrations.RemoveConstraint(
            model_name="series",
            name="one_series_each",
        ),
    ]
