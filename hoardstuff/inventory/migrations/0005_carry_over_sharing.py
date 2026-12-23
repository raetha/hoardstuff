from django.db import migrations


def carry_over(apps, schema_editor):
    """Keeps what people could do, and makes the whole-server family a group."""
    using = schema_editor.connection.alias
    Collection = apps.get_model("inventory", "Collection").objects.using(using)
    CollectionType = apps.get_model("inventory", "CollectionType").objects.using(using)
    Group = apps.get_model("groups", "Group").objects.using(using)
    Membership = apps.get_model("inventory", "Membership").objects.using(using)
    User = apps.get_model("accounts", "User").objects.using(using)

    editors = Membership.filter(role="editor")
    Collection.filter(pk__in=list(editors.values_list("collection_id", flat=True))).update(joint=True)
    editors.update(role="manager")
    if types := list(CollectionType.filter(family_on=True)):
        family = Group.create(name="Family", kind="family")
        for user in User.filter(is_active=True):
            family.people.create(user=user, manager=user.is_staff)
        family.types.set(types)


class Migration(migrations.Migration):
    # On its own, because PostgreSQL won't change a table that has rows waiting to be checked.
    dependencies = [("accounts", "0001_initial"), ("inventory", "0004_groups_and_public_links")]
    operations = [migrations.RunPython(carry_over, migrations.RunPython.noop)]
