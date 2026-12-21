from django.db import models
from django.utils.translation import gettext_lazy as _


class UserPreference(models.Model):
    """控制台按账号保存的操作偏好。一种偏好一行。"""

    username = models.CharField(max_length=255, verbose_name=_("用户名"), db_index=True)
    domain = models.CharField(max_length=255, default="domain.com", verbose_name=_("域名"))
    key = models.CharField(max_length=64, verbose_name=_("偏好标识"))
    content = models.JSONField(default=dict, verbose_name=_("偏好内容"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("更新时间"))

    class Meta:
        verbose_name = _("用户偏好")
        verbose_name_plural = _("用户偏好")
        db_table = "console_mgmt_user_preference"
        constraints = [
            models.UniqueConstraint(
                fields=["username", "domain", "key"],
                name="uniq_console_user_preference",
            ),
        ]
