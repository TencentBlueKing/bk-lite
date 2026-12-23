from django.apps import apps
from django.db import models


class App(models.Model):
    name = models.CharField(max_length=100, unique=True)
    display_name = models.CharField(max_length=100)
    description = models.TextField(null=True, blank=True)
    description_cn = models.TextField(null=True, blank=True)
    icon = models.CharField(max_length=100, null=True, blank=True)
    url = models.CharField(max_length=255)
    is_build_in = models.BooleanField(default=True)
    tags = models.JSONField(default=list)

    @staticmethod
    def builtin_enabled(name):
        return name != "itsp" or apps.is_installed("apps.itsm")

    @classmethod
    def available(cls):
        # 灰度关闭仅隐藏内置入口，保留用户授权和同名外部应用。
        rows = cls.objects.all()
        return rows if cls.builtin_enabled("itsp") else rows.exclude(name="itsp", is_build_in=True)
