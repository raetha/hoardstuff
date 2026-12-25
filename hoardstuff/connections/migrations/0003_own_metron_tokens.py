from django.db import migrations


def give_metron_tokens_to_their_people(apps, schema_editor):
    """Metron wants everyone to use a token of their own. The server's goes to its administrator, and a family's to its
    manager, if there is only one and they have none yet. Nobody can use the others any more, so those are removed."""
    alias = schema_editor.connection.alias  # a backup makes an empty database of its own, beside the one in use
    connections = apps.get_model("connections", "Connection").objects.using(alias)
    settings = apps.get_model("siteconfig", "Setting").objects.using(alias)
    people = apps.get_model("accounts", "User").objects.using(alias)
    members = apps.get_model("groups", "GroupMember").objects.using(alias)

    def give(token, holders):
        if token and len(holders) == 1:
            connections.get_or_create(service="metron", user_id=holders[0], defaults={"secret": token})

    for setting in settings.filter(key="metron_token"):
        give(setting.value, list(people.filter(is_staff=True, is_active=True).values_list("pk", flat=True)))
        setting.delete()
    for held in connections.filter(service="metron", family__isnull=False).order_by("pk"):
        managers = members.filter(group_id=held.family_id, manager=True)
        give(held.secret, list(managers.values_list("user_id", flat=True)))
        held.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("connections", "0002_initial"),
        ("accounts", "0009_address"),
        ("groups", "0004_no_types"),
        ("siteconfig", "0001_initial"),
    ]

    operations = [migrations.RunPython(give_metron_tokens_to_their_people, migrations.RunPython.noop)]
