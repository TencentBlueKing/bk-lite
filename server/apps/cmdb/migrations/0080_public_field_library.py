from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cmdb", "0079_drop_collect_sync_status"),
    ]

    operations = [
        migrations.CreateModel(
            name="PublicFieldLibrary",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Created Time")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Updated Time")),
                ("created_by", models.CharField(default="", max_length=32, verbose_name="Creator")),
                ("updated_by", models.CharField(default="", max_length=32, verbose_name="Updater")),
                ("domain", models.CharField(default="domain.com", max_length=100, verbose_name="Domain")),
                ("updated_by_domain", models.CharField(default="domain.com", max_length=100, verbose_name="updated by domain")),
                ("library_id", models.CharField(db_index=True, help_text="全局唯一标识", max_length=64, unique=True, verbose_name="公共字段库ID")),
                ("name", models.CharField(db_index=True, help_text="显示名称，支持中英文", max_length=128, verbose_name="公共字段库名称")),
                ("team", models.JSONField(default=list, help_text="关联的组织ID列表，用于权限控制", verbose_name="关联组织")),
                ("attrs", models.JSONField(default=list, help_text="字段定义模板集合，单项结构与模型 attrs 同构", verbose_name="字段定义列表")),
            ],
            options={
                "verbose_name": "公共字段库",
                "verbose_name_plural": "公共字段库",
                "db_table": "cmdb_public_field_library",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["library_id"], name="idx_public_field_lib_id"),
                    models.Index(fields=["name"], name="idx_public_field_lib_name"),
                ],
            },
        ),
    ]
