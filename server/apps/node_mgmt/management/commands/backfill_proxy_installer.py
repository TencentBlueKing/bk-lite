import hashlib
import json
import os
from pathlib import Path

from django.core import signing
from django.core.management import BaseCommand, CommandError
from django.db import transaction

from apps.core.utils.crypto.aes_crypto import AESCryptor
from apps.node_mgmt.constants.database import CloudRegionConstants, EnvVariableConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models.cloud_region import CloudRegion, SidecarEnv
from apps.node_mgmt.services.cloudregion import RegionService

INSTALLER_KEYS = (NodeConstants.NATS_INSTALLER_USERNAME_KEY, NodeConstants.NATS_INSTALLER_PASSWORD_KEY)
ROLLBACK_SALT = "node-mgmt.proxy-installer-backfill.v1"


def has_value(row):
    return row is not None and bool(str(row.value or "").strip())


def content_fingerprint(row):
    payload = json.dumps([row.value, row.type, row.description], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def before_state(row):
    if row is None:
        return None
    return {"pk": row.pk, "value": row.value, "type": row.type, "description": row.description}


def after_state(row):
    return {"pk": row.pk, "fingerprint": content_fingerprint(row)}


def write_rollback_file(path, region_id, before, after):
    snapshot = signing.dumps({"region": region_id, "before": before, "after": after}, salt=ROLLBACK_SALT)
    created = False
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        with os.fdopen(fd, "w") as stream:
            stream.write(snapshot)
            stream.flush()
            os.fsync(stream.fileno())
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        if created:
            try:
                os.unlink(path)
            except OSError:
                pass
        raise CommandError("无法保存回退记录。请使用可写安全目录和一个新的文件名；区域变更未提交。") from None


def load_rollback_snapshot(path, region_id):
    try:
        snapshot = signing.loads(path.read_text(), salt=ROLLBACK_SALT)
    except (OSError, ValueError, TypeError, signing.BadSignature):
        raise CommandError("无法读取或验证回退记录") from None
    if not isinstance(snapshot, dict) or snapshot.get("region") != region_id:
        raise CommandError("回退记录与目标区域不匹配")
    before = snapshot.get("before")
    after = snapshot.get("after")
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise CommandError("无法读取或验证回退记录")
    if any(key not in before or key not in after for key in INSTALLER_KEYS):
        raise CommandError("无法读取或验证回退记录")
    return before, after


class Command(BaseCommand):
    help = "为指定的存量 Proxy 云区域补齐安装专用账号，或按记录恢复补齐前的状态。默认只检查。"

    def add_arguments(self, parser):
        parser.add_argument("--region-id", required=True, type=int)
        parser.add_argument("--apply", action="store_true", help="实际写入；省略时不修改数据库")
        parser.add_argument("--rollback-file", type=Path, help="补齐时写入、回退时读取的回退记录")
        parser.add_argument("--restore", action="store_true", help="检查或恢复补齐前的安装账号配置")

    @transaction.atomic
    def handle(self, *args, **options):
        region_id = options["region_id"]
        region = CloudRegion.objects.select_for_update().filter(pk=region_id).first()
        if region is None:
            raise CommandError("请指定已配置 Proxy 地址的自定义云区域")

        current = {row.key: row for row in SidecarEnv.objects.select_for_update().filter(cloud_region=region, key__in=INSTALLER_KEYS)}
        if options["restore"]:
            self.restore(region_id, current, options["rollback_file"], options["apply"])
            return
        self.backfill(region, current, options["rollback_file"], options["apply"])

    def backfill(self, region, current, rollback_file, apply):
        region_id = region.pk
        if region.is_default or not (region.proxy_address or region.pending_proxy_address):
            raise CommandError("请指定已配置 Proxy 地址的自定义云区域")

        present = [key for key in INSTALLER_KEYS if has_value(current.get(key))]
        if len(present) == len(INSTALLER_KEYS):
            self.stdout.write(f"区域 {region_id} 已配置安装专用账号，无需修改")
            return
        if present:
            raise CommandError(f"区域 {region_id} 的安装账号配置不完整，请在云区域设置中核对并补齐原有账号")

        source = self._load_default_installer_rows()
        self._reject_username_conflicts(region_id, source[NodeConstants.NATS_INSTALLER_USERNAME_KEY].value)

        if not apply:
            self.stdout.write(f"区域 {region_id} 可以补齐，尚未写入")
            return
        if rollback_file is None:
            raise CommandError("实际补齐时必须使用 --rollback-file 保存回退记录")

        before = {key: before_state(current.get(key)) for key in INSTALLER_KEYS}
        after = {}
        for key in INSTALLER_KEYS:
            template = source[key]
            row = current.get(key)
            if row is None:
                row = SidecarEnv.objects.create(
                    cloud_region=region,
                    key=key,
                    value=template.value,
                    type=template.type,
                    description=template.description,
                )
            else:
                row.value = template.value
                row.type = template.type
                row.description = template.description
                row.save(update_fields=["value", "type", "description"])
            after[key] = after_state(row)
        write_rollback_file(rollback_file, region_id, before, after)
        self.stdout.write(f"已补齐区域 {region_id} 的安装专用账号并保存回退记录")
        self.stdout.write("需重新生成并升级该区域 Proxy，否则该区域安装会话会因旧 Proxy 缺少安装账号认证失败")

    def restore(self, region_id, current, rollback_file, apply):
        if rollback_file is None:
            raise CommandError("--restore 需要指定 --rollback-file")
        before, after = load_rollback_snapshot(rollback_file, region_id)

        actual_before = {key: before_state(current.get(key)) for key in INSTALLER_KEYS}
        if actual_before == before:
            self.stdout.write(f"区域 {region_id} 已处于补齐前状态")
            return

        actual_after = {key: after_state(current[key]) if key in current else None for key in INSTALLER_KEYS}
        if actual_after != after:
            raise CommandError("安装账号在补齐后已变化；请核对当前配置和回退记录，避免覆盖后续修改")
        if not apply:
            self.stdout.write(f"区域 {region_id} 可以恢复，尚未写入")
            return

        for key in INSTALLER_KEYS:
            row = current[key]
            original = before[key]
            if original is None:
                row.delete()
                continue
            row.value = original["value"]
            row.type = original["type"]
            row.description = original["description"]
            row.save(update_fields=["value", "type", "description"])
        self.stdout.write(f"已恢复区域 {region_id} 补齐前的安装账号配置")

    def _load_default_installer_rows(self):
        source = {
            row.key: row for row in SidecarEnv.objects.filter(cloud_region_id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID, key__in=INSTALLER_KEYS)
        }
        if not all(has_value(source.get(key)) for key in INSTALLER_KEYS):
            raise CommandError("默认云区域缺少安装专用账号；请先完成中心配置升级")
        password = source[NodeConstants.NATS_INSTALLER_PASSWORD_KEY]
        if password.type != EnvVariableConstants.TYPE_SECRET or not AESCryptor().try_decode(password.value):
            raise CommandError("无法验证默认云区域的安装账号密文；请先修复中心配置")
        return source

    def _reject_username_conflicts(self, region_id, installer_username):
        installer_username = str(installer_username or "").strip()
        env_vars = RegionService.get_cloud_region_envconfig(region_id, keys=["NATS_ADMIN_USERNAME", "NATS_USERNAME"])
        admin_username = env_vars.get("NATS_ADMIN_USERNAME") or os.getenv("NATS_ADMIN_USERNAME") or os.getenv("DEFAULT_ZONE_VAR_NATS_ADMIN_USERNAME")
        reserved = {admin_username, env_vars.get("NATS_USERNAME"), f"apm_region_{region_id}"}
        if installer_username in reserved:
            raise CommandError("安装账号与该区域现有 NATS 账号冲突；请先在该区域配置不冲突的安装账号")
