# -- coding: utf-8 --
# @File: app_topo_layer.py

from django.db import models

from apps.core.models.maintainer_info import MaintainerInfo
from apps.core.models.time_info import TimeInfo


class CmdbAppTopoLayer(TimeInfo, MaintainerInfo):
    """应用拓扑展示带定义（按组织 team 维护，可自定义名称/颜色/顺序/增删）。

    - 内置默认带（service/host/appService/infrastructure）在首次访问组织时惰性生成，可改名/改色/调序，不可删除。
    - 系统根（system）与「不分类(none)」不落库，由代码固定处理。
    - layer_id 在同一组织内唯一（team 为 JSON 列表，唯一性由服务层校验）。
    """

    layer_id = models.CharField(max_length=64, db_index=True, verbose_name="层ID")
    team = models.JSONField(default=list, verbose_name="关联组织", help_text="组织ID列表")
    name = models.CharField(max_length=128, verbose_name="层名称")
    color = models.CharField(max_length=32, default="", blank=True, verbose_name="层颜色")
    order = models.IntegerField(default=0, verbose_name="排序")
    is_builtin = models.BooleanField(default=False, verbose_name="是否内置默认层")

    class Meta:
        db_table = "cmdb_app_topo_layer"
        verbose_name = "应用拓扑层定义"
        verbose_name_plural = "应用拓扑层定义"
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.layer_id}({self.name})"
