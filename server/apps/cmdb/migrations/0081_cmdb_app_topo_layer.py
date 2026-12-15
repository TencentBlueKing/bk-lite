from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cmdb", "0080_public_field_library"),
    ]

    operations = [
        migrations.CreateModel(
            name="CmdbAppTopoLayer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Created Time")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Updated Time")),
                ("created_by", models.CharField(default="", max_length=32, verbose_name="Creator")),
                ("updated_by", models.CharField(default="", max_length=32, verbose_name="Updater")),
                ("domain", models.CharField(default="domain.com", max_length=100, verbose_name="Domain")),
                ("updated_by_domain", models.CharField(default="domain.com", max_length=100, verbose_name="updated by domain")),
                ("layer_id", models.CharField(db_index=True, max_length=64, verbose_name="层ID")),
                ("team", models.JSONField(default=list, help_text="组织ID列表", verbose_name="关联组织")),
                ("name", models.CharField(max_length=128, verbose_name="层名称")),
                ("color", models.CharField(blank=True, default="", max_length=32, verbose_name="层颜色")),
                ("order", models.IntegerField(default=0, verbose_name="排序")),
                ("is_builtin", models.BooleanField(default=False, verbose_name="是否内置默认层")),
            ],
            options={
                "verbose_name": "应用拓扑层定义",
                "verbose_name_plural": "应用拓扑层定义",
                "db_table": "cmdb_app_topo_layer",
                "ordering": ["order", "id"],
            },
        ),
    ]
