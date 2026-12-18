"""把已拆开的筛选身份合并回旧写法。

原 0045 把筛选 id 改成 ``@ds:<handle>:<key>__<type>`` 并复制定义、绑定、
参数引用和订阅值。功能撤销后旧代码不识别这些 id，这里做幂等反向转换：
只处理带 ``@ds:`` 前缀的身份，普通数据原样保留。

转换口径在 ``services.split_filter_identity``，导入拆分期间导出的画布包走同一套函数。
"""

from __future__ import annotations

from django.db import migrations

from apps.operation_analysis.services.split_filter_identity import restore_split_filter_document, restore_split_filters, restore_subscription_config


def remerge_split_filters(apps, schema_editor):
    del schema_editor
    for model_name, filters_on_model in (
        ("Dashboard", True),
        ("Topology", False),
        ("Screen", False),
        ("Report", False),
    ):
        model = apps.get_model("operation_analysis", model_name)
        for row in model.objects.all().iterator():
            changed_fields = []
            if filters_on_model and isinstance(row.filters, list):
                next_filters = restore_split_filters(row.filters)
                if next_filters != row.filters:
                    row.filters = next_filters
                    changed_fields.append("filters")
            next_view = restore_split_filter_document(row.view_sets)
            if next_view != row.view_sets:
                row.view_sets = next_view
                changed_fields.append("view_sets")
            next_other = restore_split_filter_document(row.other)
            if next_other != row.other:
                row.other = next_other
                changed_fields.append("other")
            if changed_fields:
                row.save(update_fields=changed_fields)

    subscription_model = apps.get_model("operation_analysis", "DashboardReportSubscription")
    manager = getattr(subscription_model, "all_objects", subscription_model._base_manager)
    for subscription in manager.all().iterator():
        next_config = restore_subscription_config(subscription.config)
        if next_config != subscription.config:
            subscription.config = next_config
            subscription.save(update_fields=["config"])


class Migration(migrations.Migration):
    dependencies = [
        ("operation_analysis", "0045_split_filters_by_datasource"),
    ]

    operations = [
        migrations.RunPython(remerge_split_filters, migrations.RunPython.noop),
    ]
