# MINIO 配置
# MINIO_EXTERNAL_ENDPOINT = os.getenv("MINIO_EXTERNAL_ENDPOINT")
# MINIO_EXTERNAL_ENDPOINT_USE_HTTPS = os.getenv("MINIO_EXTERNAL_ENDPOINT_USE_HTTPS", "0") == "1"
import os
from datetime import timedelta
from typing import List, Tuple

MINIO_BUCKET_CHECK_ON_SAVE = True
MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "minio:9000")
MINIO_USE_HTTPS = os.getenv("MINIO_USE_HTTPS", "0") == "1"
# BL-NEW-006：移除内置的默认对象存储凭据（默认凭据可导致对象存储未授权访问）。
# 仅从环境变量读取，未配置时为空，连接将因凭据无效而失败，而非以众所周知的
# 默认账户访问对象存储。
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY", "")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY", "")
MINIO_URL_EXPIRY_HOURS = timedelta(days=7)
MINIO_CONSISTENCY_CHECK_ON_START = False

MINIO_PRIVATE_BUCKETS = [
    "rewind-private",
    "munchkin-private",
    "log-alert-raw-data",  # 日志告警原始数据存储
    "monitor-alert-raw-data",  # 监控指标原始数据存储
    "apm-alert-snapshots",  # APM 告警事件指标序列快照
    "job-mgmt-private",  # 监控指标原始数据存储
    "cmdb-config-file",
    "patch-mgmt-private",  # 补丁管理 SSH 私钥
    "patch-mgmt-packages",  # 补丁管理手工 Windows 补丁包
    "operation-analysis-private",  # 运营分析 Excel 原文件与物化结果
    "rum-replay",  # RUM 回放对象；Gateway 写入，Django 用平台凭据读取
]
if "apps.itsm" in locals().get("INSTALLED_APPS", ()):
    MINIO_PRIVATE_BUCKETS.append("itsm-private")
MINIO_PUBLIC_BUCKETS = ["rewind-public", "munchkin-public"]
MINIO_POLICY_HOOKS: List[Tuple[str, dict]] = []
