# -- coding: utf-8 --
# @File: public_field_library.py

from django.db import models

from apps.core.models.maintainer_info import MaintainerInfo
from apps.core.models.time_info import TimeInfo


class PublicFieldLibrary(TimeInfo, MaintainerInfo):
    """
    公共字段库主表。

    维护一组可跨模型复用的字段定义模板。新建/编辑模型时从库中勾选字段，
    复制进目标模型 attrs，复制后字段归该模型独立管理（复制式语义，非引用）。

    设计约束：
    1. attrs 结构为字段定义列表，单项与模型 attrs 同构（attr_id/attr_name/attr_type 等），
       服务层负责结构校验，深度约束校验在应用到模型时复用 create_model_attr。
    2. 删除采用物理删除；复制式语义下库与已应用模型无引用关系，删除不影响存量模型字段。
    3. team 复用项目现有"关联组织"口径。
    4. library_id 全局唯一，name 非唯一（同名由服务层按业务规则校验）。
    """

    library_id = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        verbose_name="公共字段库ID",
        help_text="全局唯一标识",
    )
    name = models.CharField(
        max_length=128,
        db_index=True,
        verbose_name="公共字段库名称",
        help_text="显示名称，支持中英文",
    )
    team = models.JSONField(
        default=list,
        verbose_name="关联组织",
        help_text="关联的组织ID列表，用于权限控制",
    )
    attrs = models.JSONField(
        default=list,
        verbose_name="字段定义列表",
        help_text="字段定义模板集合，单项结构与模型 attrs 同构",
    )

    class Meta:
        db_table = "cmdb_public_field_library"
        verbose_name = "公共字段库"
        verbose_name_plural = "公共字段库"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["library_id"], name="idx_public_field_lib_id"),
            models.Index(fields=["name"], name="idx_public_field_lib_name"),
        ]

    def __str__(self):
        return f"{self.name} ({self.library_id})"

    def __repr__(self):
        return f"<PublicFieldLibrary: {self.library_id}>"
