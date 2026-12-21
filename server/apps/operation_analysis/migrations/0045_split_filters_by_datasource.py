"""占位迁移：筛选按数据源拆开的功能已撤销。

部分环境已经执行过原 0045 的数据拆分；这里保留同一迁移节点为空操作，
由 0046 把已拆分的筛选身份合并回旧写法。
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("operation_analysis", "0044_widen_share_visitor_username"),
    ]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, migrations.RunPython.noop),
    ]
