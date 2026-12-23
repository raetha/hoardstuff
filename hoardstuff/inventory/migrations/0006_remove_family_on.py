from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("inventory", "0005_carry_over_sharing")]
    operations = [migrations.RemoveField(model_name="collectiontype", name="family_on")]
