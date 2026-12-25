from django.db import migrations

from hoardstuff import env


def to_their_people(apps, schema_editor):
    """Metron wants everyone to use their own token. One for the whole server goes to the first administrator, and
    one for a family to its first manager, unless they have their own."""
    db = schema_editor.connection.alias
    connections = apps.get_model("connections", "Connection").objects.using(db)
    settings = apps.get_model("siteconfig", "Setting").objects.using(db)
    people = apps.get_model("accounts", "User").objects.using(db)
    members = apps.get_model("groups", "GroupMember").objects.using(db)

    def give(person, secret):
        if person and secret and not connections.filter(service="metron", user_id=person).exists():
            connections.create(service="metron", user_id=person, secret=secret)

    saved = settings.filter(key="metron_token").values_list("value", flat=True).first()
    admins = people.filter(is_staff=True, is_active=True).order_by("pk")
    give(admins.values_list("pk", flat=True).first(), env.get("METRON_TOKEN") or saved)
    settings.filter(key="metron_token").delete()
    for held in connections.filter(service="metron", user=None).order_by("pk"):
        managers = members.filter(group_id=held.family_id, manager=True).order_by("pk")
        give(managers.values_list("user_id", flat=True).first(), held.secret)
        held.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("connections", "0002_initial"),
        ("accounts", "0009_address"),
        ("groups", "0004_no_types"),
        ("siteconfig", "0001_initial"),
    ]

    operations = [migrations.RunPython(to_their_people, migrations.RunPython.noop)]
