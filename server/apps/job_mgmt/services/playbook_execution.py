import json
import shlex

from asgiref.sync import async_to_sync
from django.utils import timezone

from apps.core.logger import job_logger as logger
from apps.job_mgmt.constants import CredentialSource, ExecutionStatus
from apps.job_mgmt.models.playbook import PLAYBOOK_BUCKET
from apps.job_mgmt.services.execution_base_service import ExecutionTaskBaseService, call_target_executor
from apps.job_mgmt.services.template_revision import resolve_playbook_archive
from apps.job_mgmt.utils.playbook_archive import enforce_archive_limits
from apps.node_mgmt.utils.s3 import delete_s3_file, upload_file_to_s3
from apps.rpc.ansible import AnsibleExecutor
from config.components.nats import NATS_NAMESPACE


class PlaybookExecution(ExecutionTaskBaseService):
    def __init__(self, execution_id):
        super().__init__(execution_id, "execute_playbook_task")

    def run(self):
        logger.info(f"[{self.task_name}] 开始执行Playbook任务: execution_id={self.execution_id}")

        execution, target_list = self.prepare_execution()
        if not execution:
            return

        # 检查 Playbook 是否存在
        if not execution.playbook:
            logger.error(f"[{self.task_name}] Playbook 不存在: execution_id={self.execution_id}")
            self.update_execution_status(execution, ExecutionStatus.FAILED, finished_at=timezone.now())
            return

        try:
            use_ansible = self._should_use_ansible(execution.target_source, target_list)
        except ValueError as exc:
            self.finalize_execution(execution, self.task_name, [self.build_target_failed_result(t, str(exc)) for t in target_list])
            return
        if use_ansible:
            self._run_via_ansible(execution, target_list)
        else:
            error_msg = "Playbook 执行仅支持 Ansible 驱动的目标管理主机"
            execution.execution_results = [self.build_target_failed_result(t, error_msg) for t in target_list]
            execution.save(update_fields=["execution_results", "updated_at"])
            self.update_execution_status(execution, ExecutionStatus.FAILED, finished_at=timezone.now())

    def _run_via_ansible(self, execution, target_list: list):
        """通过 AnsibleExecutor.playbook() 执行 Playbook（异步回调）"""
        # 提交前检查是否已取消
        if self.is_cancelled(execution.id):
            logger.info(f"[{self.task_name}] 任务已取消，跳过 Playbook 提交: execution_id={self.execution_id}")
            execution.finished_at = timezone.now()
            execution.save(update_fields=["finished_at", "updated_at"])
            return

        nats_file_key = None
        try:
            nats_file_key = self._execute_playbook_via_ansible(execution, target_list)
            logger.info(f"[{self.task_name}] Ansible Playbook 任务已提交，等待回调: execution_id={self.execution_id}")
        except Exception as e:
            error_msg = f"Ansible Playbook 执行失败: {str(e)}"
            self._log_execution_failure("submit_playbook", e)
            self.finalize_execution(execution, self.task_name, [self.build_target_failed_result(t, error_msg) for t in target_list])
            # 提交失败时立即清理 NATS OS 中转文件
            cleanup_key = nats_file_key or execution.playbook_temp_file_key
            if cleanup_key:
                try:
                    async_to_sync(delete_s3_file)(cleanup_key)
                    logger.info(f"[{self.task_name}] 已清理 NATS OS 中转文件: {cleanup_key}")
                except Exception as cleanup_err:
                    logger.warning(f"[{self.task_name}] 清理 NATS OS 中转文件失败: {cleanup_key}, error={cleanup_err}")

    @classmethod
    def _execute_playbook_via_ansible(cls, execution, target_list: list) -> str | None:
        """
        通过 Ansible 执行 Playbook（异步方式）

        使用 AnsibleExecutor.playbook()，将 Playbook ZIP 文件信息和主机凭据
        传递给远端 Ansible 执行器，结果通过 NATS 回调返回。

        Returns:
            nats_file_key: 中转到 NATS OS 的文件 key，用于后续清理；无文件时返回 None
        """
        task_name = "execute_playbook_via_ansible"
        playbook = execution.playbook
        package = resolve_playbook_archive(playbook, execution.playbook_version) or playbook
        nats_file_key = None

        # 获取目标 Target 对象
        target_ids = [t.get("target_id") for t in target_list if t.get("target_id")]
        if not target_ids:
            raise ValueError("未找到有效的目标ID")

        targets = cls._load_manual_targets_for_execution(execution, target_ids)
        if not targets:
            raise ValueError("未找到有效的目标记录")

        cloud_region_id, region_target_list = cls._ansible_region_targets(targets)
        host_credentials = cls._build_host_credentials(region_target_list, execution=execution)
        ansible_node_id = cls._get_ansible_node(cloud_region_id)

        # 构建回调配置
        from apps.job_mgmt.services.ansible_callback_service import build_ansible_callback_config

        callback_config = build_ansible_callback_config(execution, f"{NATS_NAMESPACE}.ansible_task_callback")

        # 构建 extra_vars（从 execution.params 和 playbook.params 还原）
        extra_vars = cls._build_extra_vars(execution.params, package.params)

        # 将 Playbook ZIP 从 MinIO 中转到 NATS JetStream Object Store
        # ansible-executor 只能从 NATS OS 下载文件，而 Playbook 存储在 MinIO 中
        files = []
        archive = package.file
        if archive:
            archive_name = archive.name.split("/")[-1]
            nats_file_key = f"job-playbooks/{execution.id}/{archive_name}"
            logger.info(f"[{task_name}] 中转 Playbook ZIP: MinIO({PLAYBOOK_BUCKET}/{archive.name}) -> NATS OS({nats_file_key})")
            try:
                # 先固定资源边界并预留超时清理，再执行外部上传。这样 worker 在上传后
                # 任一点硬退出，Beat 都能按持久化意图完成幂等清理。
                execution.playbook_temp_file_key = nats_file_key
                execution.save(update_fields=["playbook_temp_file_key", "updated_at"])
                from apps.job_mgmt.services.completion_outbox_service import reserve_playbook_cleanup

                reserve_playbook_cleanup(execution, nats_file_key)
                minio_file = archive
                minio_file.open("rb")
                archive_info = enforce_archive_limits(minio_file)
                logger.info(f"[{task_name}] 从 MinIO 校验成功: size={archive_info.raw_size} bytes")
                async_to_sync(upload_file_to_s3)(minio_file, nats_file_key)
                logger.info(f"[{task_name}] 上传到 NATS OS 成功: key={nats_file_key}")
            except Exception as e:
                raise ValueError(f"Playbook 文件中转失败: {e}") from e
            finally:
                if "minio_file" in locals():
                    minio_file.close()

            files.append(
                {
                    "name": archive_name,
                    "file_key": nats_file_key,
                    "bucket_name": NATS_NAMESPACE,
                }
            )

        # 调用 AnsibleExecutor.playbook()
        # 最后一次检查取消状态，避免已取消但仍提交 RPC
        if cls.is_cancelled(execution.id):
            raise ValueError("任务已取消，中止 Playbook 提交")

        executor = AnsibleExecutor(ansible_node_id)
        call_target_executor(
            executor.playbook,
            protect_errors=any(t.credential_source == CredentialSource.CREDENTIAL for t in region_target_list),
            playbook_path="playbook.yml",
            host_credentials=host_credentials,
            files=files,
            extra_vars=extra_vars,
            callback=callback_config,
            task_id=str(execution.id),
            timeout=execution.timeout,
        )

        return nats_file_key

    @staticmethod
    def _build_extra_vars(params_str: str, playbook_params: list) -> dict:
        """
        从执行记录的 params 字符串和 Playbook 参数定义还原 extra_vars 字典

        params_str 有两种格式：
        1. JSON 字符串（新格式）：直接 json.loads 还原为 dict
        2. 空格分隔的值字符串（旧格式/脚本模式）：按顺序映射回参数名

        Args:
            params_str: 执行记录的参数字符串
            playbook_params: Playbook 参数定义列表

        Returns:
            dict: {param_name: param_value}
        """
        if not params_str:
            return {}

        # 优先尝试 JSON 解析（新格式）
        try:
            parsed = json.loads(params_str)
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, TypeError):
            pass

        # 旧格式兼容：空格分隔的值字符串，按顺序映射回参数名
        if not playbook_params:
            return {}

        try:
            values = shlex.split(params_str)
        except ValueError:
            values = params_str.split()

        extra_vars = {}
        for i, param_def in enumerate(playbook_params):
            name = param_def.get("name", "")
            if not name:
                continue
            if i < len(values):
                extra_vars[name] = values[i]
            elif param_def.get("default"):
                extra_vars[name] = param_def["default"]

        return extra_vars
