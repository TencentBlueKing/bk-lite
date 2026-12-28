from django.db import models, transaction
from django.db.models import JSONField
from django.db.models.expressions import BaseExpression

from apps.core.models.maintainer_info import MaintainerInfo
from apps.core.models.time_info import TimeInfo
from apps.node_mgmt.models import CloudRegion, Collector, Node


class NodeCollectorInstallStatus(models.Model):
    node = models.ForeignKey(Node, on_delete=models.CASCADE, verbose_name="节点")
    collector = models.ForeignKey(Collector, on_delete=models.CASCADE, verbose_name="采集器")
    status = models.CharField(max_length=100, verbose_name="状态")
    result = JSONField(default=dict, verbose_name="结果")

    class Meta:
        verbose_name = "节点采集器状态"
        verbose_name_plural = "节点采集器状态"


class ControllerTask(TimeInfo, MaintainerInfo):
    cloud_region = models.ForeignKey(CloudRegion, on_delete=models.CASCADE, verbose_name="云区域")
    type = models.CharField(max_length=100, verbose_name="任务类型")
    status = models.CharField(max_length=100, verbose_name="任务状态")
    work_node = models.CharField(max_length=100, blank=True, verbose_name="工作节点")
    package_version_id = models.IntegerField(default=0, verbose_name="控制器版本")
    organization_id = models.PositiveIntegerField(null=True, blank=True, verbose_name="发起组织")

    class Meta:
        verbose_name = "控制器任务"
        verbose_name_plural = "控制器任务"
        indexes = [
            models.Index(fields=["type", "status"], name="nm_ctrl_task_type_st_idx"),
        ]


class ControllerTaskNodeQuerySet(models.QuerySet):
    def update(self, **kwargs):
        if "organizations" in kwargs:
            if isinstance(kwargs["organizations"], BaseExpression):
                raise ValueError("organizations 表达式更新无法安全规范化")
            kwargs["organizations"] = ControllerTaskNode.normalized_organizations(kwargs["organizations"])
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        for obj in objs:
            obj.normalize_organizations_snapshot()
        return super().bulk_create(objs, *args, **kwargs)

    def bulk_update(self, objs, fields, *args, **kwargs):
        objs = list(objs)
        if "organizations" in fields:
            for obj in objs:
                obj.normalize_organizations_snapshot()
            with transaction.atomic(using=self.db):
                for obj in objs:
                    obj.save(update_fields=fields, using=self.db)
            return len(objs)
        return super().bulk_update(objs, fields, *args, **kwargs)


class ControllerTaskNode(models.Model):
    task = models.ForeignKey(ControllerTask, on_delete=models.CASCADE, verbose_name="任务")
    node_id = models.CharField(max_length=100, blank=True, default="", db_index=True, verbose_name="节点ID")
    ip = models.CharField(max_length=100, verbose_name="IP地址")
    node_name = models.CharField(max_length=200, default="", verbose_name="节点名称")
    os = models.CharField(max_length=100, verbose_name="操作系统")
    cpu_architecture = models.CharField(max_length=20, blank=True, default="", verbose_name="CPU架构")
    organizations = JSONField(default=list, verbose_name="所属组织")
    port = models.IntegerField(verbose_name="端口")
    username = models.CharField(max_length=100, verbose_name="用户名")
    password = models.TextField(verbose_name="密码")
    private_key = models.TextField(default="", blank=True, verbose_name="SSH私钥")
    passphrase = models.TextField(default="", blank=True, verbose_name="私钥密码短语")
    winrm_scheme = models.CharField(max_length=16, blank=True, default="https", verbose_name="WinRM协议")
    winrm_transport = models.CharField(max_length=32, blank=True, default="ntlm", verbose_name="WinRM认证方式")
    winrm_cert_validation = models.BooleanField(default=False, verbose_name="WinRM证书校验")
    connectivity_observed_at = models.DateTimeField(null=True, blank=True, verbose_name="节点提前回连时间")
    connectivity_observed_node_id = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="提前回连节点ID",
    )
    resolved_package_version_id = models.IntegerField(default=0, verbose_name="解析后的控制器版本")
    controller_version = models.CharField(max_length=500, blank=True, default="", verbose_name="卸载时控制器版本")
    status = models.CharField(max_length=100, default="", verbose_name="任务状态")
    result = JSONField(default=dict, verbose_name="结果")

    objects = ControllerTaskNodeQuerySet.as_manager()

    class Meta:
        verbose_name = "控制器任务节点"
        verbose_name_plural = "控制器任务节点"
        indexes = [
            models.Index(fields=["ip", "status"], name="nm_ctrl_node_ip_st_idx"),
            models.Index(fields=["task", "status"], name="nm_ctrl_tasknode_st_idx"),
        ]

    def normalize_organizations_snapshot(self):
        self.organizations = self.normalized_organizations(self.organizations)

    @staticmethod
    def normalized_organizations(organizations):
        if not isinstance(organizations, list) or any(isinstance(value, bool) or not isinstance(value, int) for value in organizations):
            # 非规范历史快照必须 fail closed；提前清空可避免 MySQL JSON 将 1.0
            # 反序列化为 1 后意外获得组织权限。
            return []
        return organizations

    def save(self, *args, **kwargs):
        self.normalize_organizations_snapshot()
        return super().save(*args, **kwargs)


class ControllerBulkBatch(TimeInfo, MaintainerInfo):
    """一条可分发到多台主机的控制器安装命令。"""

    token = models.CharField(max_length=64, unique=True, verbose_name="批次令牌")
    cloud_region = models.ForeignKey(CloudRegion, on_delete=models.CASCADE, verbose_name="云区域")
    organization_id = models.PositiveIntegerField(verbose_name="组织")
    package_version_id = models.PositiveIntegerField(verbose_name="控制器版本")
    max_success_count = models.PositiveIntegerField(verbose_name="最多成功台数")
    expires_at = models.DateTimeField(verbose_name="到期时间")
    status = models.CharField(max_length=20, default="active", verbose_name="批次状态")
    revoked_by = models.CharField(max_length=32, blank=True, default="", verbose_name="撤销人")
    push_targets = JSONField(default=list, verbose_name="推送目标")
    actor_scope = JSONField(default=dict, verbose_name="推送身份")

    class Meta:
        verbose_name = "控制器批量安装"
        verbose_name_plural = "控制器批量安装"


class ControllerBulkAttempt(TimeInfo):
    """批量命令在一台主机上的一次受理结果。"""

    batch = models.ForeignKey(ControllerBulkBatch, on_delete=models.CASCADE, related_name="attempts", verbose_name="批次")
    ip = models.CharField(max_length=64, blank=True, default="", verbose_name="IP地址")
    node_name = models.CharField(max_length=100, blank=True, default="", verbose_name="节点名称")
    cpu_architecture = models.CharField(max_length=20, blank=True, default="", verbose_name="CPU架构")
    node_id = models.CharField(max_length=100, blank=True, default="", verbose_name="节点ID")
    status = models.CharField(max_length=20, verbose_name="受理状态")
    message = models.CharField(max_length=500, blank=True, default="", verbose_name="结果说明")
    counts_toward_disable = models.BooleanField(default=False, verbose_name="计入失败停用")

    class Meta:
        verbose_name = "控制器批量安装受理"
        verbose_name_plural = "控制器批量安装受理"
        indexes = [
            models.Index(fields=["ip", "status"], name="nm_bulk_attempt_ip_st_idx"),
            models.Index(fields=["batch", "status"], name="nm_bulk_attempt_batch_st_idx"),
        ]


class ControllerManualInstall(TimeInfo, MaintainerInfo):
    """向导里提交的一次手动安装。不保存令牌和脚本。"""

    cloud_region = models.ForeignKey(CloudRegion, on_delete=models.CASCADE, verbose_name="云区域")
    organization_id = models.PositiveIntegerField(verbose_name="发起组织")
    package_version_id = models.IntegerField(verbose_name="控制器版本")
    os = models.CharField(max_length=100, verbose_name="操作系统")
    cpu_architecture = models.CharField(max_length=20, blank=True, default="", verbose_name="CPU架构")

    class Meta:
        verbose_name = "控制器手动安装"
        verbose_name_plural = "控制器手动安装"


class ControllerManualInstallHost(models.Model):
    record = models.ForeignKey(
        ControllerManualInstall,
        on_delete=models.CASCADE,
        related_name="hosts",
        verbose_name="手动安装",
    )
    ip = models.CharField(max_length=100, verbose_name="IP地址")
    node_name = models.CharField(max_length=200, blank=True, default="", verbose_name="节点名称")
    node_id = models.CharField(max_length=100, blank=True, default="", db_index=True, verbose_name="节点ID")

    class Meta:
        verbose_name = "控制器手动安装主机"
        verbose_name_plural = "控制器手动安装主机"


class CollectorTask(TimeInfo, MaintainerInfo):
    type = models.CharField(max_length=100, verbose_name="任务类型")
    package_version_id = models.IntegerField(default=0, verbose_name="采集器版本")
    collector_id = models.CharField(max_length=100, blank=True, default="", db_index=True, verbose_name="采集器ID")
    status = models.CharField(max_length=100, verbose_name="任务状态")

    class Meta:
        verbose_name = "采集器任务"
        verbose_name_plural = "采集器任务"


class CollectorTaskNode(models.Model):
    task = models.ForeignKey(CollectorTask, on_delete=models.CASCADE, verbose_name="任务")
    node = models.ForeignKey(Node, on_delete=models.CASCADE, verbose_name="节点")
    status = models.CharField(max_length=100, verbose_name="任务状态")
    result = JSONField(default=dict, verbose_name="结果")

    class Meta:
        verbose_name = "采集器任务节点"
        verbose_name_plural = "采集器任务节点"
