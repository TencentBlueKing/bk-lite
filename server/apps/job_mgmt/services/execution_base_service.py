from datetime import datetime
from typing import Optional, Tuple

from django.db import connections, transaction
from django.utils import timezone

from apps.core.logger import job_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.mixinx import EncryptMixin
from apps.job_mgmt.config import EXECUTION_MAX_WORKERS
from apps.job_mgmt.constants import CredentialSource, ExecutionStatus, ExecutorDriver, OSType, ScriptType, SSHCredentialType, TargetSource
from apps.job_mgmt.models import JobExecution, Target
from apps.job_mgmt.services.callback_service import send_callback
from apps.job_mgmt.services.completion_outbox_service import enqueue_terminal_effects
from apps.job_mgmt.services.execution_stream_service import build_stream_topic
from apps.job_mgmt.services.manual_target_secret import is_unconfigured_manual_message, manual_unconfigured_message
from apps.job_mgmt.services.script_normalize import normalize_script_line_endings
from apps.job_mgmt.services.shell_utils import ANSIBLE_SHELL_EXECUTABLES, build_heredoc_command, parse_shebang
from apps.job_mgmt.utils.team_authz import is_team_authorized, normalize_team
from apps.rpc.ansible import AnsibleExecutor
from apps.rpc.node_mgmt import NodeMgmt
from config.components.nats import NATS_NAMESPACE


def call_target_executor(method, *args, protect_errors, **kwargs):
    """仓库凭据调用只向 Job 历史报告错误类型，执行器异常正文可能含请求或响应。"""
    if not protect_errors:
        return method(*args, **kwargs)
    try:
        return method(*args, **kwargs)
    except Exception as exc:
        raise RuntimeError(f"凭据执行请求失败（{type(exc).__name__}）").with_traceback(exc.__traceback__) from None


def run_in_pool_thread(func, *args):
    """线程池工作线程入口。Django 连接按线程隔离，只能在本线程归还。"""
    try:
        return func(*args)
    finally:
        # 工作线程随本批结束，留下的连接没有后续使用者，不按 CONN_MAX_AGE 保留。
        connections.close_all()


def _enqueue_async_callback_safely(execution) -> None:
    """终态已落库后再写回调意图；写入失败用 savepoint 隔离，不得回滚作业结束。"""
    if not getattr(execution, "async_callback_context", None):
        return
    try:
        with transaction.atomic():
            enqueue_terminal_effects(execution)
    except Exception:
        logger.exception("async callback outbox enqueue failed; execution remains terminal: execution_id=%s", execution.id)


def _dispatch_original_callback_safely(execution) -> None:
    """原 web/nats 回调派发失败不得影响作业终态。"""
    try:
        send_callback(execution)
    except Exception:
        logger.exception("job callback dispatch failed; execution remains terminal: execution_id=%s", execution.id)


class ExecutionTaskBaseService(object):
    MAX_WORKERS = EXECUTION_MAX_WORKERS

    def __init__(self, execution_id: int, task_name: str):
        self.execution_id = execution_id
        self.task_name = task_name

    def _log_execution_failure(self, stage: str, exc: Exception):
        logger.error(
            "event=job_execution_failed execution_id=%s failed_stage=%s error_type=%s",
            self.execution_id,
            stage,
            type(exc).__name__,
            exc_info=safe_exception_info(exc),
        )

    @staticmethod
    def normalize_script_line_endings(script_content: str, script_type: str) -> str:
        """兼容入口: 转发到 :func:`apps.job_mgmt.services.script_normalize.normalize_script_line_endings`。

        保留此方法作为兼容层，确保 ``script_execution_runner``（sidecar 路径）与本类
        ``_execute_script_via_ansible``（Ansible 路径）的调用不变；权威实现已迁出。
        worker 兜底保留，处理绕过 serializer 的 NATS / 历史脏数据等场景。
        """
        return normalize_script_line_endings(script_content, script_type)

    @staticmethod
    def decrypt_password(password: Optional[str]) -> Optional[str]:
        """解密密码字段（兼容历史明文数据）"""
        if not password:
            return None
        data = {"password": password}
        EncryptMixin.decrypt_field("password", data)
        return data.get("password")

    def prepare_execution(self) -> Tuple[Optional[JobExecution], list]:
        from apps.job_mgmt.services.execution_timeout_service import ExecutionTimeoutService

        with transaction.atomic():
            try:
                execution = JobExecution.objects.select_for_update().get(id=self.execution_id)
            except JobExecution.DoesNotExist:
                logger.error(f"[{self.task_name}] 执行记录不存在: execution_id={self.execution_id}")
                return None, []

            if execution.status != ExecutionStatus.PENDING:
                logger.info(f"[{self.task_name}] 任务已离开待执行状态，不再进入执行: " f"execution_id={self.execution_id}, status={execution.status}")
                return None, []

            target_list = execution.target_list or []
            now = timezone.now()
            if not target_list:
                logger.warning(f"[{self.task_name}] 无待执行目标: execution_id={self.execution_id}")
                execution.status = ExecutionStatus.SUCCESS
                execution.started_at = now
                execution.finished_at = now
                execution.converge_deadline_at = None
                execution.save(update_fields=["status", "started_at", "finished_at", "converge_deadline_at", "updated_at"])
                return None, []

            execution.status = ExecutionStatus.RUNNING
            execution.started_at = now
            execution.converge_deadline_at = ExecutionTimeoutService.running_deadline(execution.timeout, now=now)
            execution.save(update_fields=["status", "started_at", "converge_deadline_at", "updated_at"])
        return execution, target_list

    @staticmethod
    def build_target_failed_result(target_info: dict, error_message: str) -> dict:
        return {
            "target_key": target_info.get("node_id") or str(target_info.get("target_id", "")),
            "name": target_info.get("name", ""),
            "ip": target_info.get("ip", ""),
            "status": ExecutionStatus.FAILED,
            "error_message": error_message,
        }

    @staticmethod
    def update_execution_status(
        execution: JobExecution,
        status: str,
        started_at: Optional[datetime] = None,
        finished_at: Optional[datetime] = None,
    ):
        if not isinstance(execution, JobExecution):
            update_fields = ["status", "updated_at"]
            execution.status = status
            if started_at:
                execution.started_at = started_at
                update_fields.append("started_at")
            if finished_at:
                execution.finished_at = finished_at
                update_fields.append("finished_at")
            execution.save(update_fields=update_fields)
            return True

        with transaction.atomic():
            locked = JobExecution.objects.select_for_update().get(id=execution.id)
            if locked.status in ExecutionStatus.TERMINAL_STATES or locked.status == ExecutionStatus.CANCELLING:
                execution.status = locked.status
                execution.finished_at = locked.finished_at
                execution.converge_deadline_at = locked.converge_deadline_at
                return False

            update_fields = ["status", "updated_at"]
            locked.status = status
            if started_at:
                locked.started_at = started_at
                update_fields.append("started_at")
            if finished_at:
                locked.finished_at = finished_at
                update_fields.append("finished_at")
            if status in ExecutionStatus.TERMINAL_STATES:
                locked.converge_deadline_at = None
                update_fields.append("converge_deadline_at")
            locked.save(update_fields=update_fields)
            if status in ExecutionStatus.TERMINAL_STATES:
                _enqueue_async_callback_safely(locked)

        execution.status = locked.status
        execution.started_at = locked.started_at
        execution.finished_at = locked.finished_at
        execution.converge_deadline_at = locked.converge_deadline_at
        return True

    @staticmethod
    def is_cancelled(execution_id: int) -> bool:
        """从数据库刷新并检查执行是否已被取消"""
        try:
            current_status = JobExecution.objects.filter(id=execution_id).values_list("status", flat=True).first()
            # CANCELLING（已请求取消、尚未收敛）同样视为已取消，使 Runner 检查点立即停止后续目标
            return current_status in (ExecutionStatus.CANCELLING, ExecutionStatus.CANCELLED)
        except Exception:
            return False

    @staticmethod
    def update_execution_counts(execution: JobExecution):
        """重算 success_count / failed_count 并保存。

        在事务内对当前 execution 行加 ``SELECT ... FOR UPDATE`` 锁，
        消除"读 execution_results → 计数 → 写 counts"窗口内的并发覆盖。
        计算后回写到传入的 ``execution`` 实例，保证调用方读到的字段值是最新的。
        """
        with transaction.atomic():
            locked = JobExecution.objects.select_for_update().get(id=execution.id)
            results = locked.execution_results or []
            success_count = sum(1 for r in results if r.get("status") == ExecutionStatus.SUCCESS)
            failed_count = sum(1 for r in results if r.get("status") in [ExecutionStatus.FAILED, ExecutionStatus.TIMEOUT])
            locked.success_count = success_count
            locked.failed_count = failed_count
            locked.save(update_fields=["success_count", "failed_count", "updated_at"])
        execution.success_count = success_count
        execution.failed_count = failed_count

    @classmethod
    def finalize_execution(cls, execution: JobExecution, task_name: str, results: list):
        with transaction.atomic():
            locked = JobExecution.objects.select_for_update().get(id=execution.id)
            if locked.status in ExecutionStatus.TERMINAL_STATES and locked.status != ExecutionStatus.CANCELLED:
                logger.info(
                    "[%s] 忽略迟到的执行结果: execution_id=%s, current_status=%s",
                    task_name,
                    execution.id,
                    locked.status,
                )
                return

            locked.execution_results = results
            locked.success_count = sum(1 for result in results if result.get("status") == ExecutionStatus.SUCCESS and not result.get("skip_only"))
            locked.failed_count = sum(1 for result in results if result.get("status") in (ExecutionStatus.FAILED, ExecutionStatus.TIMEOUT))
            was_cancelled = locked.status in (ExecutionStatus.CANCELLING, ExecutionStatus.CANCELLED)
            failed = locked.failed_count > 0 or any(f.get("pull_error") for f in locked.files or [] if isinstance(f, dict))
            locked.status = ExecutionStatus.CANCELLED if was_cancelled else (ExecutionStatus.FAILED if failed else ExecutionStatus.SUCCESS)
            locked.finished_at = timezone.now()
            locked.converge_deadline_at = None
            locked.save(
                update_fields=[
                    "status",
                    "converge_deadline_at",
                    "execution_results",
                    "finished_at",
                    "success_count",
                    "failed_count",
                    "updated_at",
                ]
            )
            _enqueue_async_callback_safely(locked)

        execution.status = locked.status
        execution.converge_deadline_at = None
        execution.execution_results = locked.execution_results
        execution.finished_at = locked.finished_at
        execution.success_count = locked.success_count
        execution.failed_count = locked.failed_count
        if was_cancelled:
            logger.info(
                "[%s] 任务被取消，保留已完成结果: execution_id=%s, success=%s, failed=%s",
                task_name,
                execution.id,
                execution.success_count,
                execution.failed_count,
            )
        else:
            logger.info("[%s] 任务完成: execution_id=%s, status=%s", task_name, execution.id, execution.status)

        _dispatch_original_callback_safely(execution)

    @staticmethod
    def _should_use_ansible(target_source: str, target_list: list) -> bool:
        """
        判断是否应使用 Ansible 执行

        Args:
            target_source: 目标来源
            target_list: 目标列表

        Returns:
            True 如果应使用 Ansible 执行
        """
        if target_source != TargetSource.MANUAL:
            return False

        target_ids = [t["target_id"] for t in target_list if t.get("target_id")]
        if not target_ids:
            return False
        targets = Target.objects.filter(id__in=target_ids).only("driver", "credential_source").in_bulk()
        first = targets.get(int(target_ids[0]))
        if len({t.driver for t in targets.values()}) > 1 and any(t.credential_source == CredentialSource.CREDENTIAL for t in targets.values()):
            raise ValueError("使用系统凭据的目标请按执行驱动分别提交")
        return first is not None and first.driver == ExecutorDriver.ANSIBLE

    @classmethod
    def _get_manual_targets(cls, target_list: list) -> list:
        target_ids = [t.get("target_id") for t in target_list if t.get("target_id")]
        if not target_ids:
            return []
        return list(Target.objects.filter(id__in=target_ids))

    @classmethod
    def _load_manual_targets_for_execution(cls, execution: JobExecution, target_ids: list[int]) -> list[Target]:
        """锁定并返回 runner 将要使用的手动目标快照。

        仅定时任务执行收紧到执行快照中的单一团队；快速执行、重跑和开放接口
        等没有 ``scheduled_task`` 的既有调用继续保持原授权契约。
        """

        unique_target_ids = set(target_ids)
        if not unique_target_ids:
            return []
        with transaction.atomic():
            locked_execution = (
                JobExecution.objects.select_for_update()
                .only("id", "scheduled_task_id", "enforce_scheduled_team_boundary", "team")
                .get(id=execution.id)
            )
            targets = list(Target.objects.select_for_update().filter(id__in=unique_target_ids))
            if len(targets) != len(unique_target_ids):
                raise ValueError("部分手动目标不存在")
            if locked_execution.enforce_scheduled_team_boundary:
                task_teams = normalize_team(locked_execution.team)
                if len(task_teams) != 1 or any(not is_team_authorized(target.team, task_teams) for target in targets):
                    raise ValueError("部分手动目标未授权给定时任务所属团队")
        return targets

    @classmethod
    def _contains_windows_manual_target(cls, target_list: list) -> bool:
        return any(target.os_type == OSType.WINDOWS for target in cls._get_manual_targets(target_list))

    @staticmethod
    def _partition_targets_by_os(targets: list) -> tuple[list, list]:
        linux_targets = [target for target in targets if target.os_type != OSType.WINDOWS]
        windows_targets = [target for target in targets if target.os_type == OSType.WINDOWS]
        return linux_targets, windows_targets

    @staticmethod
    def _resolve_script_interpreter(script_content: str, script_type: str) -> str:
        return parse_shebang(script_content) or ScriptType.SHELL_MAPPING.get(script_type, "bash")

    @staticmethod
    def _ansible_region_targets(targets):
        region = targets[0].cloud_region_id
        selected = [target for target in targets if target.cloud_region_id == region]
        if len(selected) != len(targets):
            if any(target.credential_source == CredentialSource.CREDENTIAL for target in targets):
                raise ValueError("使用系统凭据的 Ansible 目标请按云区域分别提交")
            logger.warning("Ansible 多区域目标沿用首个区域：cloud_region_id=%s", region)
        return region, selected

    @classmethod
    def _execute_script_via_ansible(
        cls, execution: JobExecution, target_list: list, script_content: str, script_type: str, bat_args: list[str] | None = None
    ) -> None:
        """
        通过 Ansible 执行脚本（异步方式）

        对于手动目标且使用 Ansible 驱动的情况，调用 Ansible Executor 执行脚本。
        执行结果通过 NATS 回调返回。

        Args:
            execution: 作业执行记录
            target_list: 目标列表（包含 target_id）
            script_content: 脚本内容
            script_type: 脚本类型
        """
        # 规范化换行符：与 sidecar 路径一致，类 Unix 脚本转 LF（#3404）
        script_content = cls.normalize_script_line_endings(script_content, script_type)

        # 获取所有目标的 Target 对象
        target_ids = [t.get("target_id") for t in target_list if t.get("target_id")]
        if not target_ids:
            raise ValueError("未找到有效的目标ID")

        targets = cls._load_manual_targets_for_execution(execution, target_ids)
        if not targets:
            raise ValueError("未找到有效的目标记录")

        cloud_region_id, region_target_list = cls._ansible_region_targets(targets)
        host_credentials = cls._build_host_credentials(region_target_list, execution=execution)
        linux_targets, windows_targets = cls._partition_targets_by_os(region_target_list)

        # 获取 Ansible 执行节点
        try:
            ansible_node_id = cls._get_ansible_node(cloud_region_id)
        except ValueError as e:
            raise ValueError(f"获取 Ansible 节点失败: {e}")

        # 构建回调配置
        from apps.job_mgmt.services.ansible_callback_service import build_ansible_callback_config

        callback_config = build_ansible_callback_config(execution, f"{NATS_NAMESPACE}.ansible_task_callback")
        shell_interpreter = cls._resolve_script_interpreter(script_content, script_type)
        executor = AnsibleExecutor(ansible_node_id)
        stream_log_topic = build_stream_topic(execution.id, "ansible")
        common_kwargs = {
            "callback": callback_config,
            "task_id": str(execution.id),
            "timeout": execution.timeout,
            "stream_log_topic": stream_log_topic,
            "execution_id": str(execution.id),
            "protect_errors": any(t.credential_source == CredentialSource.CREDENTIAL for t in region_target_list),
        }

        # 同一份 Python：Linux + Windows 混选时一次临时 playbook，按系统分支执行
        if script_type == ScriptType.PYTHON and linux_targets and windows_targets:
            call_target_executor(
                executor.adhoc,
                host_credentials=host_credentials,
                module="bklite_mixed_python",
                module_args=script_content,
                extra_vars={"bklite_python_interpreter": shell_interpreter},
                stream_remote_output=True,
                stream_remote_type=ScriptType.PYTHON,
                **common_kwargs,
            )
            return

        # 纯 Windows Python：走与 Bat/PowerShell 相同的文件执行路径
        if script_type == ScriptType.PYTHON and windows_targets and not linux_targets:
            call_target_executor(
                executor.adhoc,
                host_credentials=host_credentials,
                module="win_shell",
                module_args=script_content,
                extra_vars={"bklite_python_interpreter": shell_interpreter},
                stream_remote_output=True,
                stream_remote_type=ScriptType.PYTHON,
                **common_kwargs,
            )
            return

        # 根据脚本类型选择模块（纯 Linux Python / Shell 走 raw；Bat/PowerShell 走 win_shell）
        shell_mapping = {
            ScriptType.SHELL: "raw",
            ScriptType.PYTHON: "raw",
            ScriptType.POWERSHELL: "win_shell",
            ScriptType.BAT: "win_shell",
        }
        module = shell_mapping.get(script_type, "raw")
        module_args = script_content

        # Linux raw 模块：sh/bash 由流式执行器选择解释器，其他解释器走 heredoc 包装
        extra_vars = {"bklite_secret_bat_args": bat_args} if bat_args else {}
        if module == "raw":
            if shell_interpreter in ANSIBLE_SHELL_EXECUTABLES:
                extra_vars["ansible_shell_executable"] = f"/bin/{shell_interpreter}"
            else:
                command_interpreter = f"{shell_interpreter} -u" if script_type == ScriptType.PYTHON else shell_interpreter
                module_args = build_heredoc_command(command_interpreter, script_content)

        call_target_executor(
            executor.adhoc,
            host_credentials=host_credentials,
            module=module,
            module_args=module_args,
            extra_vars=extra_vars if extra_vars else None,
            stream_remote_output=module in {"raw", "win_shell"},
            stream_remote_type=script_type if module == "win_shell" else None,
            **common_kwargs,
        )

    @staticmethod
    def _get_ansible_node(cloud_region_id: int) -> str:
        """
        根据云区域ID获取 Ansible 执行节点

        Args:
            cloud_region_id: 云区域ID

        Returns:
            节点ID

        Raises:
            ValueError: 未找到可用的 Ansible 执行节点
        """
        node_mgmt = NodeMgmt()
        result = node_mgmt.node_list(
            {
                "cloud_region_id": cloud_region_id,
                "is_container": True,
                "page": 1,
                "page_size": 1,
                "skip_permission": True,
                "legacy_callsite": "job_mgmt.execution",
            }
        )
        if not isinstance(result, dict):
            raise ValueError(f"云区域 {cloud_region_id} 下未找到可用的 Ansible 执行节点")
        nodes = result.get("nodes", [])
        if not nodes:
            raise ValueError(f"云区域 {cloud_region_id} 下未找到可用的 Ansible 执行节点")
        return nodes[0]["id"]

    @staticmethod
    def _vault_host_credential(target, *, execution, actor):
        from apps.job_mgmt.services.target_vault import resolve_target_fields

        fields = resolve_target_fields(target, execution=execution, actor=actor)
        if target.os_type == OSType.WINDOWS:
            return {
                "host": target.ip,
                "connection": "winrm",
                "user": fields["username"],
                "password": fields["password"],
                "port": target.winrm_port,
                "winrm_scheme": target.winrm_scheme,
                "winrm_transport": target.winrm_transport,
                "winrm_cert_validation": target.winrm_cert_validation,
            }
        credential = {"host": target.ip, "connection": "ssh", "user": fields["username"], "port": target.ssh_port}
        if fields["auth_method"] == SSHCredentialType.KEY:
            credential["private_key_content"] = fields["private_key"]
            if fields.get("passphrase"):
                credential["private_key_passphrase"] = fields["passphrase"]
        else:
            credential["password"] = fields["password"]
        return credential

    @classmethod
    def _build_host_credentials(cls, targets: list, *, execution=None, actor=None) -> list:
        """
        构建多主机凭据列表

        Args:
            targets: Target 对象列表

        Returns:
            host_credentials 列表，每个元素包含主机连接信息
        """
        credentials = []
        for target in targets:
            if target.credential_source == CredentialSource.CREDENTIAL:
                credentials.append(cls._vault_host_credential(target, execution=execution, actor=actor))
                continue
            cls._reject_unconfigured_manual(target)

            cred = {
                "host": target.ip,
                "port": target.ssh_port if target.os_type == OSType.LINUX else target.winrm_port,
            }

            if target.os_type == OSType.LINUX:
                cred["user"] = target.ssh_user
                cred["connection"] = "ssh"
                if target.ssh_credential_type == SSHCredentialType.PASSWORD:
                    cred["password"] = cls.decrypt_password(target.ssh_password)
                    if not cred["password"]:
                        raise ValueError(manual_unconfigured_message(target.name))
                else:
                    private_key = cls._read_ssh_key_file(target)
                    if not private_key:
                        raise ValueError(manual_unconfigured_message(target.name))
                    cred["private_key_content"] = private_key
                    ssh_key_passphrase = cls.decrypt_password(target.ssh_key_passphrase)
                    if ssh_key_passphrase:
                        cred["private_key_passphrase"] = ssh_key_passphrase
            else:
                # Windows
                cred["user"] = target.winrm_user
                cred["password"] = cls.decrypt_password(target.winrm_password)
                if not cred["password"]:
                    raise ValueError(manual_unconfigured_message(target.name))
                cred["connection"] = "winrm"
                cred["winrm_scheme"] = target.winrm_scheme
                cred["winrm_transport"] = target.winrm_transport
                cred["winrm_cert_validation"] = target.winrm_cert_validation

            credentials.append(cred)
        return credentials

    @staticmethod
    def _reject_unconfigured_manual(target):
        """手动缺密时直接失败，避免用空密码发起连接。密钥文件在读取后再判断。"""
        if target.credential_source != CredentialSource.MANUAL:
            return
        if target.os_type == OSType.WINDOWS:
            if not target.winrm_user or not target.winrm_password:
                raise ValueError(manual_unconfigured_message(target.name))
            return
        if not target.ssh_user:
            raise ValueError(manual_unconfigured_message(target.name))
        if target.ssh_credential_type == SSHCredentialType.PASSWORD and not target.ssh_password:
            raise ValueError(manual_unconfigured_message(target.name))

    @staticmethod
    def _read_ssh_key_file(target) -> Optional[str]:
        """读取 Target 的 SSH 私钥文件内容；读取失败返回 None 并记录告警。

        使用上下文管理器确保异常路径也能释放文件句柄；仅捕获文件 / IO 类异常，
        避免静默吞掉非预期错误（原实现 except Exception 会掩盖权限 / IO 问题）。
        """
        if not target.ssh_key_file:
            return None
        try:
            # MinIO backend only accepts binary read mode ("rb"); text "r" raises ValueError.
            with target.ssh_key_file.open("rb") as fh:
                content = fh.read()
        except (FileNotFoundError, OSError, ValueError) as e:
            logger.warning(f"[_read_ssh_key_file] 读取 SSH 密钥文件失败: target_id={getattr(target, 'id', None)}, error={e}")
            return None
        return content.decode("utf-8") if isinstance(content, bytes) else content

    @classmethod
    def _build_ssh_credentials(cls, target: Target, *, execution=None, actor=None) -> dict:
        if target.credential_source != CredentialSource.CREDENTIAL:
            cls._reject_unconfigured_manual(target)
        if target.credential_source == CredentialSource.CREDENTIAL:
            if target.os_type != OSType.LINUX:
                raise ValueError("Windows 系统凭据只支持 Ansible/WinRM 连接")
            credential = cls._vault_host_credential(target, execution=execution, actor=actor)
            return {
                "host": target.ip,
                "username": credential["user"],
                "password": credential.get("password"),
                "private_key": credential.get("private_key_content"),
                "passphrase": credential.get("private_key_passphrase"),
                "vault": True,
                "port": target.ssh_port,
                "node_id": target.node_id,
            }
        private_key = cls._read_ssh_key_file(target) if target.ssh_credential_type == SSHCredentialType.KEY else None
        password = cls.decrypt_password(target.ssh_password)
        if target.os_type == OSType.LINUX and target.ssh_credential_type == SSHCredentialType.KEY and not private_key:
            raise ValueError(manual_unconfigured_message(target.name))
        if target.os_type == OSType.LINUX and target.ssh_credential_type == SSHCredentialType.PASSWORD and not password:
            raise ValueError(manual_unconfigured_message(target.name))
        return {
            "host": target.ip,
            "username": target.ssh_user,
            "password": password,
            "private_key": private_key,
            "passphrase": cls.decrypt_password(target.ssh_key_passphrase),
            "port": target.ssh_port,
            "node_id": target.node_id,
        }

    @classmethod
    def get_ssh_credentials(cls, target_id: int, *, execution: JobExecution | None = None) -> dict:
        """从 Target 获取 SSH 凭据信息"""
        if execution is not None:
            targets = cls._load_manual_targets_for_execution(execution, [target_id])
            return cls._build_ssh_credentials(targets[0], execution=execution)
        try:
            target = Target.objects.get(id=target_id)
        except Target.DoesNotExist:
            return {}
        return cls._build_ssh_credentials(target)

    @staticmethod
    def format_error_message(e: Exception) -> str:
        """格式化异常信息，提取关键内容"""
        error_str = str(e)
        if is_unconfigured_manual_message(error_str):
            return error_str
        error_type = type(e).__name__

        # 提取常见关键字
        keywords = ["timeout", "connection", "refused", "denied", "permission", "authentication", "unreachable", "reset"]
        hints = [kw for kw in keywords if kw.lower() in error_str.lower()]

        if hints:
            return f"执行过程出错: {error_type} ({', '.join(hints)})"
        return f"执行过程出错: {error_type} - {error_str[:200]}" if len(error_str) > 200 else f"执行过程出错: {error_type} - {error_str}"

    @staticmethod
    def normalize_executor_error(exec_result, default_message: str = "执行失败") -> str:
        """将执行器返回的错误统一映射为更友好的中文文案"""
        if isinstance(exec_result, str):
            raw_message = exec_result
            code = ""
            stage = ""
            category = ""
        elif isinstance(exec_result, dict):
            raw_message = str(exec_result.get("error") or exec_result.get("stderr") or exec_result.get("message") or exec_result.get("result") or "")
            code = str(exec_result.get("code") or "")
            stage = str(exec_result.get("stage") or "")
            category = str(exec_result.get("category") or "")
        else:
            return default_message

        message = raw_message.strip()
        if stage == "tcp_connect":
            return f"目标地址或端口不可达，请检查网络连通性和端口是否开放：{message or default_message}"
        if stage == "ssh_dial" and category == "network":
            return f"SSH连接超时或网络异常，请检查目标主机网络和端口连通性：{message or default_message}"
        if stage == "ssh_dial" and category == "auth":
            return f"SSH认证失败，请检查用户名、密码或私钥是否正确：{message or default_message}"
        if stage == "legacy_retry" and category == "compatibility":
            return f"SSH协议兼容性失败，请检查目标主机SSH算法配置：{message or default_message}"
        if stage == "session_create":
            return f"SSH会话创建失败，请检查目标主机SSH服务状态：{message or default_message}"
        if stage == "command_run" and category == "remote_timeout":
            return f"远程命令执行超时：{message or default_message}"
        if stage == "command_run" and category == "remote_exit":
            return f"远程命令执行失败：{message or default_message}"
        if code == "timeout":
            return f"执行超时：{message or default_message}"
        if message:
            return message
        return default_message
