# -- coding: utf-8 --
# @File: datasource_models.py
# @Time: 2025/11/3 16:07
# @Author: windyzhao
import uuid

from django.db import models, transaction
from django.db.models import JSONField, Q

from apps.core.models.group_info import Groups
from apps.core.models.time_info import TimeInfo
from apps.core.utils.crypto.password_crypto import PasswordCrypto
from apps.operation_analysis.constants.constants import SECRET_KEY
from apps.operation_analysis.constants.nats_namespace import resolve_nats_namespace
from apps.operation_analysis.models.maintainer import OperationAnalysisMaintainerInfo
from apps.operation_analysis.services.credential_write_policy import validate_credential_write_key
from apps.operation_analysis.services.user_messages import oa_message


class NamespacePasswordDecryptionError(ValueError):
    pass


class NameSpace(OperationAnalysisMaintainerInfo, TimeInfo):
    name = models.CharField(max_length=128, verbose_name="命名空间名称", unique=True)
    namespace = models.CharField(
        max_length=64,
        verbose_name="NATS命名空间",
        default=resolve_nats_namespace,
        help_text="NATS服务端的命名空间,用于消息主题前缀",
    )
    account = models.CharField(max_length=64, verbose_name="账号")
    password = models.CharField(max_length=128, verbose_name="密码")
    domain = models.CharField(max_length=255, verbose_name="域名")
    enable_tls = models.BooleanField(default=False, verbose_name="启用TLS", help_text="是否使用TLS安全连接(tls://)")
    desc = models.TextField(verbose_name="描述", blank=True, null=True)
    # [内部预留] 当前无产品功能依赖，仅用于历史兼容透传（导入导出/内置数据导入）；前端不暴露、运行时不校验
    is_active = models.BooleanField(default=True, verbose_name="是否启用")

    class Meta:
        db_table = "operation_analysis_namespace"
        verbose_name = "命名空间"

    def __str__(self):
        return self.name

    @staticmethod
    def encrypt_password(raw_password):
        """
        加密密码
        :param raw_password: 明文密码
        :return: 加密后的密码
        """
        if not raw_password:
            return raw_password

        validate_credential_write_key(SECRET_KEY)
        crypto = PasswordCrypto(SECRET_KEY)
        return crypto.encrypt(raw_password)

    @property
    def decrypt_password(self):
        """
        解密密码
        :return: 明文密码
        """
        if not self.password:
            return self.password

        try:
            crypto = PasswordCrypto(SECRET_KEY)
            return crypto.decrypt(self.password)
        except Exception as exc:
            raise NamespacePasswordDecryptionError(oa_message("messages.namespace_password_decrypt_failed", "命名空间密码解密失败，请重新录入密码")) from exc

    def set_password(self, raw_password):
        """
        设置加密密码
        :param raw_password: 明文密码
        """
        self.password = self.encrypt_password(raw_password)
        self._password_explicitly_encrypted = True

    def save(self, *args, **kwargs):
        if self._state.adding and self.password and not getattr(self, "_password_explicitly_encrypted", False):
            self.set_password(self.password)
        super().save(*args, **kwargs)


class DataSourceTag(OperationAnalysisMaintainerInfo, TimeInfo):
    tag_id = models.CharField(max_length=64, verbose_name="标签id", unique=True)
    name = models.CharField(max_length=64, verbose_name="标签名称", unique=True)
    desc = models.TextField(verbose_name="描述", blank=True, null=True)
    build_in = models.BooleanField(default=False, verbose_name="是否内置")

    class Meta:
        db_table = "operation_analysis_data_source_tag"
        verbose_name = "数据源标签"

    def __str__(self):
        return f"{self.name}({self.tag_id})"


class DataConnection(OperationAnalysisMaintainerInfo, TimeInfo, Groups):
    TYPE_MYSQL = "mysql"
    TYPE_POSTGRESQL = "postgresql"
    TYPE_REST_API = "rest_api"
    TYPE_ELASTICSEARCH = "elasticsearch"

    TYPE_CHOICES = [
        (TYPE_MYSQL, "MySQL"),
        (TYPE_POSTGRESQL, "PostgreSQL"),
        (TYPE_REST_API, "REST API"),
        (TYPE_ELASTICSEARCH, "Elasticsearch"),
    ]

    name = models.CharField(max_length=255, verbose_name="数据连接名称")
    connection_type = models.CharField(max_length=32, choices=TYPE_CHOICES, verbose_name="连接类型")
    description = models.TextField(verbose_name="描述", blank=True, null=True)
    is_active = models.BooleanField(default=True, verbose_name="是否启用")
    # 敏感字段（密码、Header 值）以加密后的值落库；API 层脱敏回显。
    config = JSONField(default=dict, blank=True, verbose_name="连接配置")

    class Meta:
        db_table = "operation_analysis_data_connection"
        verbose_name = "数据连接"

    def __str__(self):
        return f"{self.name}({self.connection_type})"


class DataSourceAPIModel(OperationAnalysisMaintainerInfo, TimeInfo, Groups):
    SOURCE_TYPE_NATS = "nats"
    SOURCE_TYPE_MYSQL = "mysql"
    SOURCE_TYPE_POSTGRESQL = "postgresql"
    SOURCE_TYPE_REST_API = "rest_api"
    SOURCE_TYPE_EXCEL = "excel"
    SOURCE_TYPE_PROMETHEUS = "prometheus"
    SOURCE_TYPE_ELASTICSEARCH = "elasticsearch"

    SOURCE_TYPE_CHOICES = [
        (SOURCE_TYPE_NATS, "NATS"),
        (SOURCE_TYPE_MYSQL, "MySQL"),
        (SOURCE_TYPE_POSTGRESQL, "PostgreSQL"),
        (SOURCE_TYPE_REST_API, "REST API"),
        (SOURCE_TYPE_EXCEL, "Excel"),
        (SOURCE_TYPE_PROMETHEUS, "Prometheus"),
        (SOURCE_TYPE_ELASTICSEARCH, "Elasticsearch"),
    ]

    name = models.CharField(max_length=255, verbose_name="数据源名称")
    rest_api = models.CharField(max_length=255, verbose_name="REST API URL", blank=True)
    desc = models.TextField(verbose_name="描述", blank=True, null=True)
    source_type = models.CharField(max_length=32, choices=SOURCE_TYPE_CHOICES, default=SOURCE_TYPE_NATS, verbose_name="数据来源类型")
    connection = models.ForeignKey(
        DataConnection,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="data_sources",
        verbose_name="数据连接",
    )
    connection_config = JSONField(default=dict, blank=True, verbose_name="连接配置")
    connection_overrides = JSONField(default=dict, blank=True, verbose_name="连接覆盖项")
    query_config = JSONField(default=dict, blank=True, verbose_name="取数配置")
    transform_config = JSONField(default=dict, blank=True, verbose_name="转换配置")
    excel_success_slot = models.ForeignKey(
        "operation_analysis.ExcelMaterializationSlot",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Excel 当前成功槽位",
    )
    excel_candidate_slot = models.ForeignKey(
        "operation_analysis.ExcelMaterializationSlot",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="Excel 当前候选槽位",
    )
    excel_materialization_generation = models.PositiveIntegerField(default=0, verbose_name="Excel 物化代数")
    excel_resubmit_pending = models.BooleanField(default=False, verbose_name="Excel 重算待投递")
    # [内部预留] 当前无产品功能依赖，仅用于历史兼容透传（导入导出/内置数据导入）；前端不暴露、运行时不校验
    is_active = models.BooleanField(default=True, verbose_name="是否启用")
    params = JSONField(help_text="API请求参数", verbose_name="请求参数", blank=True, null=True)
    namespaces = models.ManyToManyField(NameSpace, related_name="data_sources", help_text="会话关联的事件", verbose_name="命名空间", blank=True)
    tag = models.ManyToManyField(to=DataSourceTag, related_name="data_sources", help_text="数据源标签", blank=True)
    chart_type = JSONField(help_text="图表类型", default=list, blank=True, null=True)
    field_schema = JSONField(default=list, blank=True, help_text="接口返回字段定义（数据源级配置，表格默认列可使用）")
    is_build_in = models.BooleanField(default=False, db_index=True, verbose_name="是否内置")
    build_in_key = models.CharField(max_length=512, null=True, blank=True, unique=True, verbose_name="内置配置稳定键")
    # 用户源的跨环境身份。服务器生成，普通接口只读。内置源留空，继续用 build_in_key。
    portable_key = models.CharField(max_length=64, null=True, blank=True, unique=True, verbose_name="可移植身份")
    # 与前端 hasAppAccess / get_client 的 app 名对齐。仅内置种子写入；空表示不按模块许可隐藏。
    required_app = models.CharField(max_length=64, null=True, blank=True, verbose_name="模块许可")

    class Meta:
        db_table = "operation_analysis_data_source_api"
        verbose_name = "数据源API"
        constraints = [
            models.UniqueConstraint(fields=["name", "rest_api"], name="unique_name_rest_api"),
        ]

    @classmethod
    def ensure_portable_key(cls, pk: int) -> str:
        """只补空身份。已有钥匙原样返回，不写名称、参数或其他字段。"""
        with transaction.atomic():
            row = cls.objects.select_for_update().filter(pk=pk, is_build_in=False).first()
            if row is None:
                raise cls.DoesNotExist(f"datasource {pk} has no user identity")
            if row.portable_key:
                return row.portable_key
            candidate = str(uuid.uuid4())
            updated = (
                cls.objects.filter(pk=pk, is_build_in=False)
                .filter(
                    Q(portable_key__isnull=True) | Q(portable_key=""),
                )
                .update(portable_key=candidate)
            )
            if updated:
                return candidate
            return cls.objects.values_list("portable_key", flat=True).get(pk=pk)

    def save(self, *args, **kwargs):
        if not self.is_build_in and not self.portable_key:
            if self.pk and not self._state.adding:
                self.portable_key = type(self).ensure_portable_key(self.pk)
            else:
                self.portable_key = str(uuid.uuid4())
        super().save(*args, **kwargs)
