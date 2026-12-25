from django.db import models

from apps.core.models.maintainer_info import MaintainerInfo
from apps.core.models.time_info import TimeInfo
from apps.node_mgmt.constants.database import CloudRegionConstants


def cloud_region_routing_name(source) -> str:
    """返回云区域运行身份。RPC 行优先 zone_name，缺失时回退 name。"""
    if source is None:
        return ""
    if isinstance(source, dict):
        return str(source.get("zone_name") or source.get("name") or "").strip()
    routing_name = getattr(source, "routing_name", None)
    if routing_name:
        return str(routing_name).strip()
    return str(getattr(source, "zone_name", "") or getattr(source, "name", "") or "").strip()


class CloudRegion(TimeInfo, MaintainerInfo):
    name = models.CharField(unique=True, max_length=100, verbose_name="云区域名称")
    zone_name = models.CharField(unique=True, max_length=100, verbose_name="云区域运行身份")
    introduction = models.TextField(blank=True, verbose_name="云区域介绍")
    proxy_address = models.CharField(max_length=255, blank=True, default="", verbose_name="代理地址")
    pending_proxy_address = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        default=None,
        verbose_name="待生效代理地址",
    )
    pending_proxy_address_created_at = models.DateTimeField(
        blank=True,
        null=True,
        verbose_name="代理地址变更发起时间",
    )

    @property
    def is_default(self) -> bool:
        return self.id == CloudRegionConstants.DEFAULT_CLOUD_REGION_ID

    @property
    def routing_name(self) -> str:
        return (self.zone_name or self.name or "").strip()

    def save(self, *args, **kwargs):
        if not (self.zone_name or "").strip():
            self.zone_name = self.name
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = list(set(update_fields) | {"zone_name"})
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = "云区域"
        verbose_name_plural = "云区域"


class SidecarEnv(models.Model):
    key = models.CharField(max_length=100)
    value = models.TextField(default="", verbose_name="变量内容")
    type = models.CharField(max_length=20, default="")
    description = models.TextField(blank=True, verbose_name="描述")
    cloud_region = models.ForeignKey(CloudRegion, default=1, on_delete=models.CASCADE, verbose_name="云区域")
    is_pre = models.BooleanField(default=False, verbose_name="是否预置变量")

    class Meta:
        verbose_name = "Sidecar环境变量"
        verbose_name_plural = "Sidecar环境变量"
        unique_together = ("key", "cloud_region")


class CloudRegionService(models.Model):
    cloud_region = models.ForeignKey(CloudRegion, on_delete=models.CASCADE, verbose_name="云区域")
    name = models.CharField(max_length=100, verbose_name="服务名称")
    deployed_status = models.SmallIntegerField(default=0, verbose_name="部署状态")
    deployed_message = models.TextField(blank=True, verbose_name="部署信息")
    status = models.CharField(max_length=50, verbose_name="服务状态")
    message = models.TextField(blank=True, verbose_name="服务信息")
    description = models.TextField(blank=True, verbose_name="服务描述")

    class Meta:
        verbose_name = "云区域服务"
        verbose_name_plural = "云区域服务"
        unique_together = ("cloud_region", "name")
