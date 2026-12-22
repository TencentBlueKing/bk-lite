from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("operation_analysis", "0046_remerge_split_filters_to_legacy_identity"),
    ]

    operations = [
        migrations.AddField(
            model_name="dashboardreportexecution",
            name="render_slot",
            field=models.PositiveSmallIntegerField(editable=False, null=True, unique=True),
        ),
    ]
