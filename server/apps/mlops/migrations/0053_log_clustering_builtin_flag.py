from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("mlops", "0052_timeseries_builtin_flag"),
    ]

    operations = [
        migrations.AddField(
            model_name="logclusteringtrainjob",
            name="is_builtin",
            field=models.BooleanField(default=False, verbose_name="内置记录"),
        ),
        migrations.AddField(
            model_name="logclusteringserving",
            name="is_builtin",
            field=models.BooleanField(default=False, verbose_name="内置记录"),
        ),
    ]
