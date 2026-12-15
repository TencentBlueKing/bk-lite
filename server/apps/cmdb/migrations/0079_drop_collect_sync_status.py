from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("cmdb", "0078_immediate_collection"),
    ]

    operations = [
        migrations.RemoveField(model_name="collectmodels", name="sync_status"),
        migrations.RemoveField(model_name="collectmodels", name="sync_round"),
    ]
