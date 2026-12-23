import uuid

from django.db import models
from django.db.models import JSONField

from apps.core.models.maintainer_info import MaintainerInfo
from apps.core.models.time_info import TimeInfo
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models.cloud_region import CloudRegion
from apps.node_mgmt.utils.collector_tags import normalize_collector_tags

OS_TYPE = (
    ("linux", "Linux"),
    ("windows", "Windows"),
)


class Controller(TimeInfo, MaintainerInfo):
    os = models.CharField(max_length=50, choices=OS_TYPE, verbose_name="操作系统类型")
    cpu_architecture = models.CharField(max_length=20, blank=True, default=NodeConstants.X86_64_ARCH, verbose_name="CPU架构")
    name = models.CharField(max_length=100, verbose_name="控制器名称")
    description = models.TextField(blank=True, verbose_name="控制器描述")
    version_command = models.CharField(max_length=500, blank=True, default="", verbose_name="获取版本命令")

    class Meta:
        verbose_name = "控制器信息"
        verbose_name_plural = "控制器信息"
        unique_together = ("os", "cpu_architecture", "name")


class Node(TimeInfo, MaintainerInfo):
    id = models.CharField(primary_key=True, max_length=100, verbose_name="节点ID")
    name = models.CharField(max_length=100, verbose_name="节点名称")
    ip = models.CharField(max_length=30, verbose_name="IP地址")
    operating_system = models.CharField(max_length=50, choices=OS_TYPE, verbose_name="操作系统类型")
    cpu_architecture = models.CharField(max_length=20, blank=True, default="", verbose_name="CPU架构")
    collector_configuration_directory = models.CharField(max_length=200, verbose_name="采集器配置目录")
    metrics = JSONField(default=dict, verbose_name="指标")
    status = JSONField(default=dict, verbose_name="状态")
    tags = JSONField(default=list, verbose_name="标签")
    log_file_list = JSONField(default=list, verbose_name="日志文件列表")
    cloud_region = models.ForeignKey(CloudRegion, default=1, on_delete=models.CASCADE, verbose_name="云区域")
    install_method = models.CharField(max_length=50, default=ControllerConstants.AUTO, verbose_name="安装方式")
    node_type = models.CharField(
        max_length=50,
        default=ControllerConstants.NODE_TYPE_HOST,
        verbose_name="节点类型",
    )
    cmdb_id = models.CharField(max_length=64, blank=True, default="", db_index=True, verbose_name="CMDB实例ID")
    monitor_id = models.CharField(max_length=200, blank=True, default="", db_index=True, verbose_name="监控实例ID")
    push_status = JSONField(default=dict, verbose_name="跨模块推送状态")

    class Meta:
        verbose_name = "节点信息"
        verbose_name_plural = "节点信息"


class NodeOrganization(TimeInfo, MaintainerInfo):
    node = models.ForeignKey(Node, on_delete=models.CASCADE, verbose_name="节点")
    organization = models.IntegerField(verbose_name="组织id")

    class Meta:
        verbose_name = "节点组织"
        verbose_name_plural = "节点组织"
        unique_together = ("node", "organization")


class Collector(TimeInfo, MaintainerInfo):
    ServiceType = (
        ("exec", "执行任务"),
        ("svc", "服务"),
    )

    id = models.CharField(primary_key=True, max_length=100, verbose_name="采集器ID")
    name = models.CharField(max_length=100, verbose_name="采集器名称")
    service_type = models.CharField(max_length=100, choices=ServiceType, verbose_name="服务类型")
    node_operating_system = models.CharField(max_length=50, choices=OS_TYPE, verbose_name="节点操作系统类型")
    cpu_architecture = models.CharField(max_length=20, blank=True, default=NodeConstants.X86_64_ARCH, verbose_name="CPU架构")
    executable_path = models.CharField(max_length=200, verbose_name="可执行文件路径")
    execute_parameters = models.CharField(max_length=200, verbose_name="执行参数")
    validation_parameters = models.CharField(blank=True, null=True, max_length=200, verbose_name="验证参数")
    default_template = models.TextField(blank=True, null=True, verbose_name="默认模板")
    introduction = models.TextField(blank=True, verbose_name="采集器介绍")
    icon = models.CharField(max_length=100, default="", verbose_name="图标key")
    controller_default_run = models.BooleanField(default=False, verbose_name="控制器默认运行")
    default_config = JSONField(default=dict, verbose_name="默认初始化的配置")
    tags = JSONField(default=list, verbose_name="标签")
    package_name = models.CharField(max_length=100, blank=True, default="", verbose_name="包名称")
    is_pre = models.BooleanField(default=True, verbose_name="是否预定义")
    imported_package_version = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="已导入探针包版本",
    )

    class Meta:
        verbose_name = "采集器信息"
        verbose_name_plural = "采集器信息"
        unique_together = ("node_operating_system", "cpu_architecture", "name")

    def save(self, *args, **kwargs):
        self.tags = normalize_collector_tags(self.tags, self.node_operating_system, self.cpu_architecture)
        super().save(*args, **kwargs)


class CollectorDefaultBackfill(models.Model):
    """新写入的内置采集器等待给已纳管节点补预置配置。"""

    STATUS_PENDING = "pending"
    STATUS_RUNNING = "running"
    STATUS_DONE = "done"
    STATUS_FAILED = "failed"

    collector = models.OneToOneField(
        Collector,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="default_backfill",
        verbose_name="采集器",
    )
    status = models.CharField(max_length=16, default=STATUS_PENDING, verbose_name="状态")
    attempts = models.PositiveSmallIntegerField(default=0, verbose_name="连续无进展次数")
    cursor_id = models.CharField(max_length=100, blank=True, default="", verbose_name="续跑节点")
    saw_failure = models.BooleanField(default=False, verbose_name="本轮出现失败")
    locked_at = models.DateTimeField(null=True, blank=True, verbose_name="领取时间")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="更新时间")

    class Meta:
        verbose_name = "采集器默认配置补齐"
        verbose_name_plural = "采集器默认配置补齐"
        indexes = [
            models.Index(fields=["status", "created_at"], name="node_backfill_status_created"),
        ]


class CollectorConfiguration(TimeInfo, MaintainerInfo):
    id = models.CharField(primary_key=True, max_length=100, verbose_name="配置ID")
    name = models.CharField(unique=True, max_length=100, verbose_name="配置名称")
    config_template = models.TextField(blank=True, verbose_name="配置模板")
    collector = models.ForeignKey(Collector, on_delete=models.CASCADE, null=True, blank=True, verbose_name="采集器")
    nodes = models.ManyToManyField(Node, through="NodeCollectorConfiguration", blank=True, verbose_name="节点")
    cloud_region = models.ForeignKey(CloudRegion, default=1, on_delete=models.CASCADE, verbose_name="云区域")
    is_pre = models.BooleanField(default=False, verbose_name="是否预定义")
    env_config = JSONField(default=dict, verbose_name="环境变量配置")

    class Meta:
        verbose_name = "采集器配置信息"
        verbose_name_plural = "采集器配置信息"

    # uuid
    def save(self, *args, **kwargs):
        if not self.id:
            self.id = str(uuid.uuid4().hex)
        super().save(*args, **kwargs)


class NodeCollectorConfiguration(models.Model):
    node = models.ForeignKey("Node", on_delete=models.CASCADE)
    collector_config = models.ForeignKey("CollectorConfiguration", on_delete=models.CASCADE)

    class Meta:
        unique_together = ("node", "collector_config")


class ChildConfig(TimeInfo, MaintainerInfo):
    id = models.CharField(primary_key=True, max_length=100, verbose_name="子配置ID")
    collect_type = models.CharField(max_length=50, verbose_name="采集类型")
    config_type = models.CharField(max_length=50, verbose_name="配置类型")
    content = models.TextField(verbose_name="内容")
    collector_config = models.ForeignKey(CollectorConfiguration, on_delete=models.CASCADE, verbose_name="采集器配置")
    env_config = JSONField(default=dict, verbose_name="环境变量配置")
    sort_order = models.IntegerField(default=0, verbose_name="排序序号")
    config_section = models.CharField(max_length=50, blank=True, default="", verbose_name="配置段")

    class Meta:
        verbose_name = "子配置"
        verbose_name_plural = "子配置"
        ordering = [
            "sort_order",
            "created_at",
        ]  # 默认按排序序号排序，次要按创建时间排序

    # uuid
    def save(self, *args, **kwargs):
        if not self.id:
            self.id = str(uuid.uuid4().hex)
        super().save(*args, **kwargs)


class Action(TimeInfo, MaintainerInfo):
    node = models.ForeignKey(Node, on_delete=models.CASCADE, verbose_name="节点")
    action = JSONField(default=list, verbose_name="操作")

    class Meta:
        verbose_name = "操作信息"
        verbose_name_plural = "操作信息"


class CollectorDispatchHold(TimeInfo):
    """节点上的某个采集器暂不下发。没有这行表示照常下发。"""

    node = models.ForeignKey(Node, on_delete=models.CASCADE, verbose_name="节点")
    collector = models.ForeignKey(Collector, on_delete=models.CASCADE, verbose_name="采集器")

    class Meta:
        verbose_name = "采集器暂不下发"
        verbose_name_plural = "采集器暂不下发"
        unique_together = ("node", "collector")


class SidecarApiToken(TimeInfo, MaintainerInfo):
    node_id = models.CharField(max_length=100, default="", verbose_name="节点ID")
    token = models.CharField(max_length=250, verbose_name="Token")

    class Meta:
        verbose_name = "Sidecar API Token"
        verbose_name_plural = "Sidecar API Token"
