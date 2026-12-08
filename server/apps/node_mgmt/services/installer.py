import shlex

from asgiref.sync import async_to_sync
from django.db import transaction
from django.db.models import Q
from nats.js.errors import ObjectNotFoundError

from apps.core.exceptions.base_app_exception import BaseAppException, ValidationAppException
from apps.core.utils.crypto.aes_crypto import AESCryptor
from apps.node_mgmt.constants.database import DatabaseConstants
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.constants.package import PackageConstants
from apps.node_mgmt.models import Node, PackageVersion, SidecarEnv
from apps.node_mgmt.models.installer import CollectorTask, CollectorTaskNode, ControllerTask, ControllerTaskNode
from apps.node_mgmt.models.node_version import NodeComponentVersion
from apps.node_mgmt.services.install_token import InstallTokenService
from apps.node_mgmt.services.installer_session import InstallerSessionService
from apps.node_mgmt.services.node_identity import assert_cloud_ips_available
from apps.node_mgmt.services.package import PackageService
from apps.node_mgmt.utils.architecture import normalize_cpu_architecture
from apps.node_mgmt.utils.permission import normalize_orgs
from apps.node_mgmt.utils.s3 import download_file_by_s3
from apps.node_mgmt.utils.task_result_schema import normalize_task_result_for_read

_UNKNOWN_CONTROLLER_VERSION = "unknown"
_CONTROLLER_VERSION_LIMIT = 500


def _fit_controller_versions(versions: list[str]) -> str:
    chosen: list[str] = []
    for version in versions:
        candidate = ",".join([*chosen, version])
        if len(candidate) > _CONTROLLER_VERSION_LIMIT:
            break
        chosen.append(version)
    return ",".join(chosen)


def _controller_versions_for_nodes(node_ids: list[str]) -> dict[str, str]:
    wanted = [node_id for node_id in dict.fromkeys(node_ids) if node_id]
    if not wanted:
        return {}
    grouped: dict[str, list[str]] = {}
    rows = NodeComponentVersion.objects.filter(node_id__in=wanted, component_type="controller").order_by("id").values_list("node_id", "version")
    for node_id, version in rows:
        text = str(version or "").strip()
        if not text or text == _UNKNOWN_CONTROLLER_VERSION:
            continue
        bucket = grouped.setdefault(str(node_id), [])
        if text not in bucket:
            bucket.append(text)
    return {node_id: _fit_controller_versions(versions) for node_id, versions in grouped.items()}


class InstallerService:
    AUTO_INSTALL_MODE = "auto"
    MANUAL_INSTALL_MODE = "manual"

    @staticmethod
    def validate_controller_package_os(package_version_id: int, target_os: str) -> PackageVersion | None:
        if target_os not in {NodeConstants.WINDOWS_OS, NodeConstants.LINUX_OS}:
            raise BaseAppException(f"Unsupported operating system: {target_os}")
        package_obj = PackageVersion.objects.filter(id=package_version_id).first()
        if not package_obj:
            # Preserve the existing not-found handling at the task boundary; this
            # guard is specifically responsible for rejecting an existing package
            # that would route the batch through the wrong operating-system path.
            return None
        if package_obj.os != target_os:
            raise BaseAppException(f"Controller package operating system mismatch: package={package_obj.os}, target={target_os}")
        return package_obj

    @staticmethod
    def requires_manual_recovery(result) -> bool:
        if not isinstance(result, dict):
            return False
        failure = result.get("failure")
        if isinstance(failure, dict) and failure.get("type") == "manual_recovery_required":
            return True
        for step in result.get("steps") or []:
            if not isinstance(step, dict):
                continue
            details = step.get("details")
            if not isinstance(details, dict):
                continue
            step_failure = details.get("failure")
            if details.get("error_type") == "manual_recovery_required" or (
                isinstance(step_failure, dict) and step_failure.get("type") == "manual_recovery_required"
            ):
                return True
        return False

    @staticmethod
    def normalize_required_cpu_architecture(os_name: str, cpu_architecture: str) -> str:
        normalized_arch = normalize_cpu_architecture(cpu_architecture)
        if not normalized_arch:
            raise BaseAppException(f"Missing or unsupported CPU architecture for os={os_name}")

        if os_name == NodeConstants.WINDOWS_OS and normalized_arch != NodeConstants.X86_64_ARCH:
            raise BaseAppException(f"Unsupported CPU architecture for os={os_name}: {normalized_arch}")

        return normalized_arch

    @staticmethod
    def resolve_package_by_architecture(package_seed_id: int, cpu_architecture: str) -> PackageVersion:
        package_obj = PackageService.resolve_package_by_architecture(package_seed_id, cpu_architecture)
        if not package_obj:
            raise BaseAppException("Package version not found")
        normalized_arch = normalize_cpu_architecture(cpu_architecture)
        is_legacy_x86_controller = (
            not package_obj.cpu_architecture
            and normalized_arch == NodeConstants.X86_64_ARCH
            and package_obj.type == "controller"
            and package_obj.object == "Controller"
        )
        if package_obj.cpu_architecture == normalized_arch or not normalized_arch or is_legacy_x86_controller:
            return package_obj
        raise BaseAppException(
            f"No package found for os={package_obj.os}, object={package_obj.object}, version={package_obj.version}, arch={normalized_arch}"
        )

    @staticmethod
    def match_collector_package(package_obj: PackageVersion | None, target_os: str, cpu_architecture: str) -> PackageVersion:
        """返回与目标节点 OS、CPU 架构一致的采集器包。

        解析失败、操作系统不一致或架构不一致时直接拒绝。空架构不再退回种子包，
        因此 Linux 节点不会装上 Windows 包。x86_64 仍接受同系统的历史空架构包。
        """
        if package_obj is None:
            raise ValidationAppException("Package version not found")
        if package_obj.type != PackageConstants.TYPE_COLLECTOR:
            raise ValidationAppException("Package is not a collector package")
        if target_os not in {NodeConstants.LINUX_OS, NodeConstants.WINDOWS_OS}:
            raise ValidationAppException(f"Unsupported operating system: {target_os}")

        normalized_arch = normalize_cpu_architecture(cpu_architecture)
        if not normalized_arch:
            raise ValidationAppException(f"Missing or unsupported CPU architecture for os={target_os}")
        if target_os == NodeConstants.WINDOWS_OS and normalized_arch != NodeConstants.X86_64_ARCH:
            raise ValidationAppException(f"Unsupported CPU architecture for os={target_os}: {normalized_arch}")
        if package_obj.os != target_os:
            raise ValidationAppException(f"Collector package operating system mismatch: package={package_obj.os}, target={target_os}")

        resolved = PackageService.resolve_package_by_architecture(package_obj.id, normalized_arch)
        if resolved is None or resolved.os != target_os:
            raise ValidationAppException(
                f"No collector package found for os={target_os}, object={package_obj.object}, "
                f"version={package_obj.version}, arch={normalized_arch}"
            )

        resolved_arch = normalize_cpu_architecture(resolved.cpu_architecture)
        legacy_x86 = not resolved.cpu_architecture and normalized_arch == NodeConstants.X86_64_ARCH
        if resolved_arch != normalized_arch and not legacy_x86:
            raise ValidationAppException(
                f"Collector package architecture mismatch: package={resolved.os}/{resolved.cpu_architecture or 'unknown'}, "
                f"target={target_os}/{normalized_arch}"
            )
        return resolved

    @staticmethod
    def _collector_install_nodes(node_ids) -> tuple[str, str, list[Node]]:
        requested_ids: list[str] = []
        seen: set[str] = set()
        for node_id in node_ids or []:
            if node_id in (None, ""):
                continue
            node_key = str(node_id)
            if node_key in seen:
                continue
            seen.add(node_key)
            requested_ids.append(node_key)

        nodes = list(Node.objects.filter(id__in=requested_ids))
        if not requested_ids or len(nodes) != len(requested_ids):
            raise ValidationAppException("Node not found")

        operating_systems = {node.operating_system for node in nodes}
        architectures = {normalize_cpu_architecture(node.cpu_architecture) for node in nodes}
        if len(operating_systems) != 1:
            raise ValidationAppException("Selected nodes must share the same operating system")
        if len(architectures) != 1:
            raise ValidationAppException("Selected nodes must share the same CPU architecture")
        return operating_systems.pop(), architectures.pop(), nodes

    @staticmethod
    def installer_metadata(target_os: str, cpu_architecture: str = "") -> dict:
        if target_os not in {NodeConstants.WINDOWS_OS, NodeConstants.LINUX_OS}:
            raise BaseAppException(f"Unsupported operating system: {target_os}")
        normalized_arch = normalize_cpu_architecture(cpu_architecture)
        return {
            "os": target_os,
            "cpu_architecture": normalized_arch,
            **InstallerSessionService.installer_artifact(target_os, normalized_arch),
        }

    @staticmethod
    def installer_manifest() -> dict:
        return {
            "default_version": InstallerConstants.DEFAULT_INSTALLER_VERSION,
            "artifacts": {
                NodeConstants.WINDOWS_OS: {
                    NodeConstants.X86_64_ARCH: InstallerService.installer_metadata(NodeConstants.WINDOWS_OS, NodeConstants.X86_64_ARCH)
                },
                NodeConstants.LINUX_OS: {
                    NodeConstants.X86_64_ARCH: InstallerService.installer_metadata(NodeConstants.LINUX_OS, NodeConstants.X86_64_ARCH),
                    NodeConstants.ARM64_ARCH: InstallerService.installer_metadata(NodeConstants.LINUX_OS, NodeConstants.ARM64_ARCH),
                },
            },
        }

    @staticmethod
    def get_install_command(
        user,
        ip,
        node_id,
        os,
        package_id,
        cloud_region_id,
        organizations,
        node_name,
        install_mode=MANUAL_INSTALL_MODE,
        cpu_architecture: str = "",
        task_node_id: int | None = None,
        execution_id: str = "",
        execution_attempt: int | None = None,
        execution_deadline_unix: int | None = None,
    ):
        """
        获取安装命令（生成包含临时 token 的 curl 命令）

        :param user: 用户名
        :param ip: 节点IP
        :param node_id: 节点ID
        :param os: 操作系统
        :param package_id: 安装包ID
        :param cloud_region_id: 云区域ID
        :param organizations: 组织列表
        :param node_name: 节点名称
        :return: curl 命令字符串
        """
        # 从云区域环境变量中获取服务器地址
        normalized_arch = InstallerService.normalize_required_cpu_architecture(os, cpu_architecture)

        objs = SidecarEnv.objects.filter(cloud_region=cloud_region_id)
        server_url = None
        for obj in objs:
            if obj.key == NodeConstants.SERVER_URL_KEY:
                server_url = obj.value
                break

        if not server_url:
            raise BaseAppException(f"Missing NODE_SERVER_URL in cloud region {cloud_region_id}")

        # 生成限时令牌（30分钟有效，最多使用5次）
        token = InstallTokenService.generate_install_token(
            node_id=node_id,
            ip=ip,
            user=user,
            os=os,
            package_id=package_id,
            cloud_region_id=cloud_region_id,
            organizations=organizations,
            node_name=node_name,
            cpu_architecture=normalized_arch,
            install_mode=install_mode,
            task_node_id=task_node_id,
            execution_id=execution_id,
            execution_attempt=execution_attempt,
            execution_deadline_unix=execution_deadline_unix,
        )

        # 根据操作系统生成不同的安装命令
        if os == NodeConstants.LINUX_OS:
            install_command = InstallerService.get_linux_bootstrap_command(token, install_mode=install_mode)
        elif os == NodeConstants.WINDOWS_OS:
            # Windows: 返回新的 OpenAPI 接口地址，不走 webhook
            # 客户端直接调用此接口获取 JSON 配置信息
            install_command = f"{server_url.rstrip('/')}/api/v1/node_mgmt/open_api/installer/session?token={token}"
        else:
            raise BaseAppException(f"Unsupported operating system: {os}")

        return install_command

    @staticmethod
    @transaction.atomic
    def install_controller(
        cloud_region_id,
        work_node,
        package_version_id,
        nodes,
        cpu_architecture: str,
        created_by: str = "",
        domain: str = "domain.com",
        organization_id: int | None = None,
    ):
        """安装控制器"""
        node_operating_systems = {node.get("os") or NodeConstants.LINUX_OS for node in nodes}
        if len(node_operating_systems) != 1:
            raise BaseAppException("A controller installation batch must use one operating system")
        InstallerService.validate_controller_package_os(package_version_id, node_operating_systems.pop())
        assert_cloud_ips_available(cloud_region_id, nodes)
        task_obj = ControllerTask.objects.create(
            cloud_region_id=cloud_region_id,
            work_node=work_node,
            package_version_id=package_version_id,
            type="install",
            status="waiting",
            organization_id=organization_id,
            created_by=created_by,
            updated_by=created_by,
            domain=domain,
            updated_by_domain=domain,
        )
        creates = []
        aes_obj = AESCryptor()
        for node in nodes:
            normalized_arch = InstallerService.normalize_required_cpu_architecture(
                node["os"],
                node.get("cpu_architecture") or cpu_architecture,
            )
            # 加密密码（如果有）
            password = aes_obj.encode(node["password"]) if node.get("password") else ""
            # 加密私钥（如果有）
            private_key = aes_obj.encode(node["private_key"]) if node.get("private_key") else ""
            # 加密密码短语（如果有）
            passphrase = aes_obj.encode(node["passphrase"]) if node.get("passphrase") else ""

            creates.append(
                ControllerTaskNode(
                    task_id=task_obj.id,
                    node_id=node.get("node_id", ""),
                    ip=node["ip"],
                    node_name=node["node_name"],
                    os=node["os"],
                    cpu_architecture=normalized_arch,
                    organizations=node["organizations"],
                    port=node["port"],
                    username=node["username"],
                    password=password,
                    private_key=private_key,
                    passphrase=passphrase,
                    winrm_scheme=node.get("winrm_scheme", "https"),
                    winrm_transport=node.get("winrm_transport", "ntlm"),
                    winrm_cert_validation=node.get("winrm_cert_validation", False),
                    status="waiting",
                )
            )
        ControllerTaskNode.objects.bulk_create(creates, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)
        return task_obj.id

    @staticmethod
    # 获取手动安装节点状态
    def get_manual_install_status(nodes):
        """获取手动安装节点状态"""
        exists_id = Node.objects.filter(id__in=nodes).values("id")
        exists_id_set = {item["id"] for item in exists_id}
        result = []
        for node_id in nodes:
            info = {"node_id": node_id, "status": ""}
            if node_id in exists_id_set:
                info["status"] = "installed"
                result.append(info)
            else:
                info["status"] = "waiting"
                result.append(info)
        return result

    @staticmethod
    @transaction.atomic
    def uninstall_controller(
        cloud_region_id,
        work_node,
        nodes,
        created_by: str = "",
        domain: str = "domain.com",
        organization_id: int | None = None,
    ):
        """卸载控制器"""
        task_obj = ControllerTask.objects.create(
            cloud_region_id=cloud_region_id,
            work_node=work_node,
            type="uninstall",
            status="waiting",
            organization_id=organization_id,
            created_by=created_by,
            updated_by=created_by,
            domain=domain,
            updated_by_domain=domain,
        )
        creates = []
        aes_obj = AESCryptor()
        versions = _controller_versions_for_nodes([str(node.get("node_id") or "") for node in nodes])
        for node in nodes:
            # 加密密码（如果有）
            password = aes_obj.encode(node["password"]) if node.get("password") else ""
            # 加密私钥（如果有）
            private_key = aes_obj.encode(node["private_key"]) if node.get("private_key") else ""
            # 加密密码短语（如果有）
            passphrase = aes_obj.encode(node["passphrase"]) if node.get("passphrase") else ""
            node_id = str(node.get("node_id") or "")

            creates.append(
                ControllerTaskNode(
                    task_id=task_obj.id,
                    node_id=node_id,
                    ip=node["ip"],
                    node_name=node.get("node_name", ""),
                    os=node["os"],
                    cpu_architecture=node.get("cpu_architecture", ""),
                    organizations=node.get("organizations", []),
                    port=node["port"],
                    username=node["username"],
                    password=password,
                    private_key=private_key,
                    passphrase=passphrase,
                    winrm_scheme=node.get("winrm_scheme", "https"),
                    winrm_transport=node.get("winrm_transport", "ntlm"),
                    winrm_cert_validation=node.get("winrm_cert_validation", False),
                    controller_version=versions.get(node_id, ""),
                    status="waiting",
                )
            )
        ControllerTaskNode.objects.bulk_create(creates, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)
        return task_obj.id

    @staticmethod
    def get_authorized_controller_task_nodes(task_id, authorized_nodes=None, scope=None):
        task_nodes = ControllerTaskNode.objects.filter(task_id=task_id).select_related("task").order_by("id")
        if authorized_nodes is None:
            return list(task_nodes)

        authorized_ids = {str(node_id) for node_id in authorized_nodes.values_list("id", flat=True)}
        linked_nodes = list(task_nodes.filter(node_id__in=authorized_ids))
        if scope is None:
            return linked_nodes

        snapshot_node_ids = {str(node_id) for node_id in task_nodes.values_list("node_id", flat=True) if node_id}
        existing_node_ids = {str(node_id) for node_id in Node.objects.filter(id__in=snapshot_node_ids).values_list("id", flat=True)}
        data_team_ids = set(scope.data_team_ids)
        historical_nodes = []
        for item in task_nodes:
            if item.node_id and str(item.node_id) in existing_node_ids:
                continue
            snapshot_organizations = normalize_orgs(item.organizations)
            is_legacy_empty_snapshot = item.organizations in (None, [])
            # Empty-org historical rows stay visible to task owners (via
            # get_authorized_controller_task_node_queryset) and superusers so
            # uninstall progress does not blank out after Node.delete().
            if snapshot_organizations & data_team_ids:
                historical_nodes.append(item)
            elif is_legacy_empty_snapshot and getattr(scope, "is_superuser", False):
                historical_nodes.append(item)
            elif is_legacy_empty_snapshot and getattr(scope, "username", None):
                historical_nodes.append(item)
        return sorted([*linked_nodes, *historical_nodes], key=lambda item: item.id)

    @staticmethod
    def get_authorized_controller_task_node_queryset(
        task_id,
        authorized_nodes=None,
        scope=None,
        request_user=None,
    ):
        """返回可重试的任务节点，同时满足数据范围与历史任务归属。"""
        scoped_task_nodes = InstallerService.get_authorized_controller_task_nodes(
            task_id,
            authorized_nodes=authorized_nodes,
            scope=scope,
        )
        scoped_ids = [task_node.id for task_node in scoped_task_nodes]
        task_nodes = ControllerTaskNode.objects.filter(id__in=scoped_ids).select_related("task").order_by("id")
        if getattr(request_user, "is_superuser", False):
            return task_nodes

        username = getattr(request_user, "username", "") if request_user is not None else ""
        domain = getattr(request_user, "domain", "") if request_user is not None else ""
        snapshot_node_ids = {str(task_node.node_id) for task_node in scoped_task_nodes if task_node.node_id}
        existing_node_ids = {str(node_id) for node_id in Node.objects.filter(id__in=snapshot_node_ids).values_list("id", flat=True)}
        historical_task_node_ids = [
            task_node.id for task_node in scoped_task_nodes if not task_node.node_id or str(task_node.node_id) not in existing_node_ids
        ]
        historical_node_filter = Q(pk__in=historical_task_node_ids)
        historical_owner_filter = Q(pk__in=[])
        if username and domain:
            historical_owner_filter = historical_node_filter & Q(task__created_by=username, task__domain=domain)
        return task_nodes.filter(~historical_node_filter | historical_owner_filter)

    @staticmethod
    def install_controller_nodes(task_id, authorized_nodes=None, scope=None):
        """获取控制器安装节点信息"""
        if scope is None or not all(hasattr(scope, field) for field in ("username", "domain", "is_superuser")):
            task_nodes = InstallerService.get_authorized_controller_task_nodes(
                task_id,
                authorized_nodes=authorized_nodes,
                scope=scope,
            )
        else:
            task_nodes = InstallerService.get_authorized_controller_task_node_queryset(
                task_id,
                authorized_nodes=authorized_nodes,
                scope=scope,
                request_user=scope,
            )

        result = []
        for task_node in task_nodes:
            task_result = (task_node.result or {}).copy()
            if task_node.connectivity_observed_at:
                task_result[InstallerConstants.CONNECTIVITY_OBSERVED_KEY] = True
                task_result[InstallerConstants.CONNECTIVITY_OBSERVED_NODE_ID_KEY] = task_node.connectivity_observed_node_id
                task_result[InstallerConstants.CONNECTIVITY_OBSERVED_AT_KEY] = task_node.connectivity_observed_at.isoformat()
            result.append(
                dict(
                    task_node_id=task_node.id,
                    node_id=task_node.node_id,
                    ip=task_node.ip,
                    os=task_node.os,
                    cpu_architecture=task_node.cpu_architecture,
                    node_name=task_node.node_name,
                    organizations=task_node.organizations,
                    username=task_node.username,
                    port=task_node.port,
                    winrm_scheme=task_node.winrm_scheme,
                    winrm_transport=task_node.winrm_transport,
                    winrm_cert_validation=task_node.winrm_cert_validation,
                    status=task_node.status,
                    result=normalize_task_result_for_read(task_result),
                )
            )
        return result

    @staticmethod
    def install_collector(collector_package, nodes):
        """安装采集器"""
        target_os, target_arch, node_rows = InstallerService._collector_install_nodes(nodes)
        package_obj = PackageVersion.objects.filter(id=collector_package).first()
        resolved_package = InstallerService.match_collector_package(package_obj, target_os, target_arch)
        task_obj = CollectorTask.objects.create(
            type="install",
            status="waiting",
            package_version_id=resolved_package.id,
        )
        creates = []
        for node in node_rows:
            creates.append(
                CollectorTaskNode(
                    task_id=task_obj.id,
                    node_id=node.id,
                    status="waiting",
                )
            )
        CollectorTaskNode.objects.bulk_create(creates, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)
        return task_obj.id

    @staticmethod
    def uninstall_collector(collector_id, node_ids):
        """创建采集器卸载任务。节点必须已经存在。"""
        requested = [str(node_id) for node_id in node_ids if node_id]
        nodes = list(Node.objects.filter(id__in=requested))
        found = {node.id for node in nodes}
        if not requested or any(node_id not in found for node_id in requested):
            raise BaseAppException("node does not exist")
        task_obj = CollectorTask.objects.create(
            type="uninstall",
            status="waiting",
            package_version_id=0,
            collector_id=collector_id,
        )
        CollectorTaskNode.objects.bulk_create(
            [CollectorTaskNode(task_id=task_obj.id, node_id=node_id, status="waiting") for node_id in requested],
            batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE,
        )
        return task_obj.id

    @staticmethod
    def install_collector_nodes(task_id):
        """获取采集器安装节点信息"""
        task_nodes = CollectorTaskNode.objects.filter(task_id=task_id).select_related("node")
        result = []
        for task_node in task_nodes:
            result.append(
                dict(
                    node_id=task_node.node_id,
                    status=task_node.status,
                    result=normalize_task_result_for_read(task_node.result),
                    ip=task_node.node.ip,
                    os=task_node.node.operating_system,
                    # organizations=task_node.node.nodeorganization_set.values_list("organization", flat=True),
                )
            )
        return result

    @staticmethod
    def download_windows_installer(cpu_architecture: str = ""):
        installer = InstallerSessionService.installer_artifact(NodeConstants.WINDOWS_OS, cpu_architecture)
        return async_to_sync(download_file_by_s3)(installer["object_key"])

    @staticmethod
    def download_windows_bootstrap():
        object_key = InstallerConstants.build_latest_bootstrap_path(NodeConstants.WINDOWS_OS, NodeConstants.X86_64_ARCH)
        try:
            return async_to_sync(download_file_by_s3)(object_key)
        except ObjectNotFoundError as exc:
            raise ValidationAppException("没有匹配的引导程序") from exc

    @staticmethod
    def download_linux_installer(cpu_architecture: str = ""):
        installer = InstallerSessionService.installer_artifact(NodeConstants.LINUX_OS, cpu_architecture)
        return async_to_sync(download_file_by_s3)(installer["object_key"])

    @staticmethod
    def get_linux_bootstrap_command(token: str, install_mode: str = MANUAL_INSTALL_MODE) -> str:
        token_data = InstallTokenService.inspect_token_data(token)
        session = InstallerSessionService.build_session_config(token, token_data=token_data)
        server_url = session["server_url"].replace("/api/v1/node_mgmt/open_api/node", "")
        bootstrap_url = f"{server_url}/api/v1/node_mgmt/open_api/installer/linux_bootstrap?token={token}"
        quoted_bootstrap_url = shlex.quote(bootstrap_url)

        shell_detection = (
            'if command -v sh >/dev/null 2>&1; then bootstrap_shell="$(command -v sh)"; '
            'elif command -v bash >/dev/null 2>&1; then bootstrap_shell="$(command -v bash)"; '
            "else echo 'Error: controller installation requires sh or bash' >&2; exit 1; fi; "
        )

        if install_mode == InstallerService.AUTO_INSTALL_MODE:
            privilege_detection = (
                'if [ "$(id -u)" -eq 0 ]; then '
                "bootstrap_privilege=root; "
                "elif command -v sudo >/dev/null 2>&1; then "
                'if sudo -n "$bootstrap_shell" -c true >/dev/null 2>&1; then bootstrap_privilege=sudo_non_interactive; '
                "else echo 'Error: automatic installation requires root or passwordless sudo for the current user'; exit 1; fi; "
                "else echo 'Error: root or sudo is required to install controller'; exit 1; fi; "
            )
        else:
            privilege_detection = (
                'if [ "$(id -u)" -eq 0 ]; then '
                "bootstrap_privilege=root; "
                "elif command -v sudo >/dev/null 2>&1; then bootstrap_privilege=sudo_interactive; "
                "else echo 'Error: root or sudo is required to install controller'; exit 1; fi; "
            )

        command = (
            f"{shell_detection}{privilege_detection}"
            'umask 077; bootstrap_file="$(mktemp)" || exit 1; '
            'cleanup_bootstrap() { rm -f "$bootstrap_file"; }; '
            "trap cleanup_bootstrap 0; trap 'exit 1' 1 2 15; "
            f'curl -fsSLk {quoted_bootstrap_url} -o "$bootstrap_file" || exit 1; '
            "bootstrap_status=0; "
            'if [ "$bootstrap_privilege" = root ]; then "$bootstrap_shell" "$bootstrap_file" || bootstrap_status=$?; '
            'elif [ "$bootstrap_privilege" = sudo_non_interactive ]; then '
            'sudo -n "$bootstrap_shell" "$bootstrap_file" || bootstrap_status=$?; '
            'else sudo "$bootstrap_shell" "$bootstrap_file" || bootstrap_status=$?; fi; '
            'exit "$bootstrap_status"'
        )
        if install_mode == InstallerService.MANUAL_INSTALL_MODE:
            # 手动命令会直接粘贴到用户当前的登录 Shell 中执行。使用子 Shell
            # 隔离内部 exit，既保留安装退出码，也不结束用户的登录会话。
            return f"( {command} )"
        return command
