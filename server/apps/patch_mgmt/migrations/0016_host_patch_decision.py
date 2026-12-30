import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("patch_mgmt", "0015_windowspatchdetail_update_ids"),
    ]

    operations = [
        migrations.CreateModel(
            name="HostPatchDecision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Created Time")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Updated Time")),
                ("created_by", models.CharField(default="", max_length=32, verbose_name="Creator")),
                ("updated_by", models.CharField(default="", max_length=32, verbose_name="Updater")),
                ("domain", models.CharField(default="domain.com", max_length=100, verbose_name="Domain")),
                ("updated_by_domain", models.CharField(default="domain.com", max_length=100, verbose_name="updated by domain")),
                ("kb_number", models.CharField(max_length=32, verbose_name="确认时的 KB")),
                ("package_sha256", models.CharField(blank=True, default="", max_length=64, verbose_name="确认时的安装包哈希")),
                (
                    "decision",
                    models.CharField(
                        choices=[("install", "需要安装"), ("skip", "不需要安装")],
                        max_length=16,
                        verbose_name="确认结果",
                    ),
                ),
                (
                    "binding",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="patch_decisions",
                        to="patch_mgmt.hostbaselinebinding",
                        verbose_name="主机基线绑定",
                    ),
                ),
                (
                    "patch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="host_decisions",
                        to="patch_mgmt.patch",
                        verbose_name="确认时的补丁",
                    ),
                ),
                (
                    "requirement",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="patch_decisions",
                        to="patch_mgmt.baselinerequirement",
                        verbose_name="基线要求",
                    ),
                ),
            ],
            options={
                "verbose_name": "主机补丁确认",
                "verbose_name_plural": "主机补丁确认",
                "db_table": "patch_host_patch_decision",
                "unique_together": {("binding", "requirement")},
            },
        ),
    ]
