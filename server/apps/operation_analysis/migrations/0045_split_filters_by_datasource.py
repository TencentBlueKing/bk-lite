from django.db import migrations


def split_filters(apps, schema_editor):
    del apps, schema_editor
    from apps.operation_analysis.services.filter_source_split import split_saved_canvases_and_subscriptions

    split_saved_canvases_and_subscriptions()


class Migration(migrations.Migration):
    dependencies = [
        ("operation_analysis", "0044_widen_share_visitor_username"),
    ]

    operations = [
        migrations.RunPython(split_filters, migrations.RunPython.noop),
    ]
