"""运营分析专用的操作者字段。

登录用户名最多 150 字符（``apps.base.models.user.User.username``）。
共享抽象 ``MaintainerInfo`` 仍是 32，其他应用的列不随这次改动变长。
运营分析的具体模型改继承这里，只让这些表的 ``created_by`` / ``updated_by`` 扩到 150。
"""

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.core.models.maintainer_info import MaintainerInfo

OPERATOR_USERNAME_MAX_LENGTH = 150


class OperationAnalysisMaintainerInfo(MaintainerInfo):
    created_by = models.CharField(_("Creator"), max_length=OPERATOR_USERNAME_MAX_LENGTH, default="")
    updated_by = models.CharField(_("Updater"), max_length=OPERATOR_USERNAME_MAX_LENGTH, default="")

    class Meta:
        abstract = True
