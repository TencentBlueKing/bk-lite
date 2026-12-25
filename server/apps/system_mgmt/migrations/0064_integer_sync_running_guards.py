from django.db import migrations, models
from django.db.models import F


def backfill_integer_running_guards(apps, schema_editor):
    alias = schema_editor.connection.alias
    for model_name in ("UserSyncRun", "IMNotificationSyncRun"):
        model = apps.get_model("system_mgmt", model_name)
        runs = model.objects.using(alias)
        runs.filter(status="running").update(running_guard_int=0)
        runs.exclude(status="running").update(running_guard_int=F("id"))


class Migration(migrations.Migration):
    dependencies = [
        ("system_mgmt", "0063_channel_teams_bot_type"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="usersyncrun",
            name="uniq_user_sync_run_guard_per_source",
        ),
        migrations.RemoveConstraint(
            model_name="imnotificationsyncrun",
            name="uniq_im_sync_run_guard_per_account_association",
        ),
        migrations.AddField(
            model_name="usersyncrun",
            name="running_guard_int",
            field=models.BigIntegerField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name="imnotificationsyncrun",
            name="running_guard_int",
            field=models.BigIntegerField(editable=False, null=True),
        ),
        migrations.RunPython(backfill_integer_running_guards, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="usersyncrun",
            name="running_guard",
        ),
        migrations.RemoveField(
            model_name="imnotificationsyncrun",
            name="running_guard",
        ),
        migrations.RenameField(
            model_name="usersyncrun",
            old_name="running_guard_int",
            new_name="running_guard",
        ),
        migrations.RenameField(
            model_name="imnotificationsyncrun",
            old_name="running_guard_int",
            new_name="running_guard",
        ),
        migrations.AlterField(
            model_name="usersyncrun",
            name="running_guard",
            field=models.BigIntegerField(default=0, editable=False),
        ),
        migrations.AlterField(
            model_name="imnotificationsyncrun",
            name="running_guard",
            field=models.BigIntegerField(default=0, editable=False),
        ),
        migrations.AddConstraint(
            model_name="usersyncrun",
            constraint=models.UniqueConstraint(
                fields=("source", "running_guard"),
                name="uniq_user_sync_run_guard_per_source",
            ),
        ),
        migrations.AddConstraint(
            model_name="imnotificationsyncrun",
            constraint=models.UniqueConstraint(
                fields=("account_association", "running_guard"),
                name="uniq_im_sync_run_guard_per_account_association",
            ),
        ),
    ]
