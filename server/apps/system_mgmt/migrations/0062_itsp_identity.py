from django.db import migrations


class Migration(migrations.Migration):
    # 保留试点库和 0064 汇合点的历史。仅在安装内置服务台时由 itsm.0036 迁移身份。
    dependencies = [
        ("system_mgmt", "0061_group_is_builtin"),
        ("console_mgmt", "0006_sla_notices"),
    ]

    operations = []
