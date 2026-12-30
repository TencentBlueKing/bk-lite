import os
import shlex
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.apps import apps
from django.utils import timezone

from apps.core.logger import job_logger as logger
from apps.job_mgmt.constants import CredentialSource, ExecutionStatus, ExecutorDriver, OSType, TargetSource
from apps.job_mgmt.models import JobExecution, Target
from apps.job_mgmt.services.dangerous_checker import DangerousChecker
from apps.job_mgmt.services.execution_base_service import ExecutionTaskBaseService, call_target_executor, run_in_pool_thread
from apps.job_mgmt.services.execution_timeout_service import ExecutionTimeoutService
from apps.job_mgmt.services.source_distribution_plan import split_target_files, write_path
from apps.job_mgmt.services.source_target_file import is_unresolved_source_file
from apps.job_mgmt.utils.i18n import job_message
from apps.rpc.ansible import AnsibleExecutor
from apps.rpc.executor import Executor
from config.components.nats import NATS_NAMESPACE

DEFAULT_RPC_TIMEOUT = int(os.getenv("JOB_MGMT_RPC_TIMEOUT", "60"))
ANSIBLE_TASK_POLL_INTERVAL = 1


class FileDistributionRunner(ExecutionTaskBaseService):
    def __init__(self, execution_id: int):
        super().__init__(execution_id, "distribute_files_task")
        self._prepared_manual_dirs = set()

    def run(self):
        logger.info(f"[{self.task_name}] 开始执行文件分发任务: execution_id={self.execution_id}")
        execution, target_list = self.prepare_execution()
        if not execution:
            return
        if self._handle_distribution_path_blocked(execution, target_list, self.task_name):
            return

        files = list(execution.files or [])
        if any(is_unresolved_source_file(item) for item in files):
            from apps.job_mgmt.services.source_pull import schedule

            schedule(execution)
            return
        self.write_files(execution, target_list, files)

    def write_files(self, execution, target_list, files):
        if not files or not any(item.get("file_key") for item in files if isinstance(item, dict)):
            logger.warning(f"[{self.task_name}] 无文件需要分发: execution_id={self.execution_id}")
            self.update_execution_status(execution, ExecutionStatus.SUCCESS, finished_at=timezone.now())
            return

        target_path = execution.target_path
        overwrite = execution.overwrite_strategy == "overwrite"
        async_pairs, sync_targets = self._partition_distribution_targets(execution, target_list)
        if async_pairs:
            from apps.job_mgmt.services.windows_ansible_file_distribution import WindowsAnsibleFileDistributionService

            WindowsAnsibleFileDistributionService.ensure_scheduled(
                execution,
                async_pairs,
                files,
                target_path,
                overwrite,
                sync_expected=bool(sync_targets),
            )
        if sync_targets:
            results = self.run_distribution_for_targets(execution, sync_targets, files, target_path, overwrite, self.task_name)
        else:
            results = []
        if async_pairs:
            from apps.job_mgmt.services.windows_ansible_file_distribution import WindowsAnsibleFileDistributionService

            WindowsAnsibleFileDistributionService.record_sync_results(execution.id, results)
            WindowsAnsibleFileDistributionService.arm_fixed_deadline(execution.id, len(files))
            return
        self.finalize_execution(execution, self.task_name, results)

    def run_distribution_for_targets(
        self,
        execution: JobExecution,
        target_list: list,
        files: list,
        target_path: str,
        overwrite: bool,
        task_name: str,
    ):
        results = []
        workers = min(self.MAX_WORKERS, len(target_list)) or 1
        for batch_start in range(0, len(target_list), workers):
            if isinstance(execution, JobExecution) and ExecutionTimeoutService.renew_running(execution.id, work_units=len(files) or 1) is None:
                break
            batch = target_list[batch_start : batch_start + workers]
            with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                futures = {
                    pool.submit(
                        run_in_pool_thread,
                        self.distribute_file_to_target,
                        t,
                        execution.target_source,
                        files,
                        target_path,
                        execution.timeout,
                        overwrite,
                        execution.id,
                        execution,
                    ): t
                    for t in batch
                }
                for future in as_completed(futures):
                    target_info = futures[future]
                    try:
                        result = future.result()
                        results.append(result)
                        logger.info(f"[{task_name}] 目标 {target_info.get('name')} 分发完成: status={result['status']}")
                    except Exception as e:
                        self._log_execution_failure("collect_distribution_result", e)
                        results.append(self.build_target_failed_result(target_info, str(e)))

            # 本批完成后检查是否已取消，取消则不再提交后续批次（不依赖 future.cancel 竞速）
            if self.is_cancelled(execution.id):
                logger.info(f"[{task_name}] 检测到取消，停止提交剩余目标: execution_id={execution.id}")
                break
        return results

    def _partition_distribution_targets(self, execution: JobExecution, target_list: list) -> tuple[list, list]:
        """手动 Windows Ansible 目标交给短轮询状态机，其余目标保持原来的同步分发。"""
        if execution.target_source != TargetSource.MANUAL:
            return [], list(target_list)
        numeric_ids = []
        for info in target_list:
            try:
                numeric_ids.append(int(info.get("target_id")))
            except (TypeError, ValueError):
                continue
        found = {target.id: target for target in Target.objects.filter(id__in=numeric_ids)} if numeric_ids else {}
        async_pairs = []
        sync_targets = []
        for info in target_list:
            try:
                target = found.get(int(info.get("target_id")))
            except (TypeError, ValueError):
                target = None
            if target is not None and target.os_type == OSType.WINDOWS and target.driver == ExecutorDriver.ANSIBLE:
                async_pairs.append((info, target))
            else:
                sync_targets.append(info)
        return async_pairs, sync_targets

    def _handle_distribution_path_blocked(self, execution: JobExecution, target_list: list, task_name: str) -> bool:
        check_result = DangerousChecker.check_path(execution.target_path, execution.team)
        if check_result.can_execute:
            for directory in dict.fromkeys(write_path(execution.target_path, f) for f in execution.files or [] if f.get("source_dir")):
                check_result = DangerousChecker.check_path(directory, execution.team)
                if not check_result.can_execute:
                    break
        if check_result.can_execute:
            return False

        forbidden_rules = [r["rule_name"] for r in check_result.forbidden]
        error_msg = job_message(
            None,
            "error.dangerous_path_forbidden",
            "Target path is high-risk and cannot be used for distribution: {rules}",
            rules=", ".join(forbidden_rules),
        )
        logger.warning(f"[{task_name}] {error_msg}")
        self.update_execution_status(execution, ExecutionStatus.FAILED, finished_at=timezone.now())
        execution.execution_results = [self.build_target_failed_result(t, error_msg) for t in target_list]
        execution.save(update_fields=["execution_results", "updated_at"])
        return True

    def fail_source_pull(self, execution):
        # 没有执行目标写入，不能把它们计为写入失败。
        self.finalize_execution(execution, self.task_name, [])

    def distribute_file_to_target(
        self,
        target_info: dict,
        target_source: str,
        files: list,
        target_path: str,
        timeout: int,
        overwrite: bool = True,
        execution_id: int = 0,
        execution: JobExecution | None = None,
    ) -> dict:
        result = self._build_distribution_target_result(target_info)

        # 执行前检查是否已取消
        if execution_id and self.is_cancelled(execution_id):
            result["status"] = ExecutionStatus.CANCELLED
            result["error_message"] = job_message(None, "error.cancelled_skip_distribute", "Task cancelled; distribution skipped")
            result["finished_at"] = timezone.now().isoformat()
            return result

        success = True
        try:
            manual_target = None
            if target_source == TargetSource.MANUAL and execution is not None:
                target_id = target_info.get("target_id")
                if not target_id:
                    raise ValueError("手动目标缺少 target_id")
                manual_target = self._load_manual_targets_for_execution(execution, [target_id])[0]
            writes, skipped = split_target_files(files, target_info)
            result["file_results"].extend(skipped)
            prepared = set()
            for file_item in writes:
                # 每个文件分发前检查是否已取消
                if execution_id and self.is_cancelled(execution_id):
                    result["status"] = ExecutionStatus.CANCELLED
                    result["error_message"] = job_message(
                        None,
                        "error.cancelled_skip_remaining_files",
                        "Task cancelled; remaining file distribution skipped",
                    )
                    result["finished_at"] = timezone.now().isoformat()
                    return result
                file_result = {"file_name": file_item.get("name", ""), "success": False, "error": ""}
                directory = write_path(target_path, file_item)
                if file_item.get("source_dir"):
                    file_result["source_dir"] = file_item["source_dir"]
                file_key = file_item.get("file_key", "")
                file_name = file_item.get("name", "")

                try:
                    if target_source in (TargetSource.NODE_MGMT, TargetSource.SYNC):
                        node_id = target_info.get("node_id")
                        if file_item.get("source_dir") and directory not in prepared:
                            self.prepare_node_directory(node_id, directory, target_info.get("os"), timeout)
                            prepared.add(directory)
                        exec_result = self.download_to_local_target(
                            file_key, file_name, directory, timeout, overwrite, node_id, target_info.get("os")
                        )
                    else:
                        target_id = target_info.get("target_id")
                        if not target_id:
                            raise ValueError("手动目标缺少 target_id")
                        if execution is None:
                            exec_result = self.download_to_manual_target(file_item, target_id, directory, timeout, overwrite)
                        else:
                            exec_result = self.download_to_manual_target(
                                file_item,
                                target_id,
                                directory,
                                timeout,
                                overwrite,
                                execution=execution,
                                target_obj=manual_target,
                            )

                    file_ok, file_error = self.parse_distribution_exec_result(exec_result)
                    file_result["success"] = file_ok
                    file_result["error"] = file_error
                    if not file_ok:
                        success = False

                except Exception as e:
                    file_result["error"] = self.normalize_executor_error(str(e), "文件分发失败")
                    success = False
                    self._log_execution_failure("distribute_file", e)

                result["file_results"].append(file_result)

        except Exception as e:
            success = False
            result["error_message"] = f"分发异常: {self.normalize_executor_error(str(e), '文件分发失败')}"
            self._log_execution_failure("load_distribution_target", e)

        self.summarize_distribution_result(result, success, files, target_path)
        if result["file_results"] and all(item.get("skipped") for item in result["file_results"]):
            result["skip_only"] = True
        return result

    @staticmethod
    def _build_distribution_target_result(target_info: dict) -> dict:
        return {
            "target_key": target_info.get("node_id") or str(target_info.get("target_id", "")),
            "name": target_info.get("name", ""),
            "ip": target_info.get("ip", ""),
            "status": ExecutionStatus.PENDING,
            "stdout": "",
            "stderr": "",
            "exit_code": None,
            "error_message": "",
            "file_results": [],
            "started_at": timezone.now().isoformat(),
            "finished_at": "",
        }

    @staticmethod
    def prepare_node_directory(node_id, path, os_type, timeout):
        if not os_type and node_id:
            from apps.node_mgmt.models import Node

            os_type = Node.objects.filter(id=node_id).values_list("operating_system", flat=True).first()
        windows = str(os_type).lower() == OSType.WINDOWS or (len(path) > 2 and path[1] == ":")
        if windows:
            quoted = path.replace("'", "''")
            command = f"$ErrorActionPreference='Stop'; [void][IO.Directory]::CreateDirectory('{quoted}')"
        else:
            command = f"mkdir -p -- {shlex.quote(path)}"
        result = Executor(node_id).execute_local(command, timeout=timeout, shell="powershell" if windows else "sh")
        ok, _ = FileDistributionRunner.parse_distribution_exec_result(result)
        if not ok:
            raise ValueError("无法创建目标目录")

    @staticmethod
    def download_to_local_target(
        file_key: str, file_name: str, target_path: str, timeout: int, overwrite: bool, node_id: str, os_type: str | None = None
    ):
        FileDistributionRunner.prepare_node_directory(node_id, target_path, os_type, timeout)
        executor = Executor(node_id)
        return executor.download_to_local(
            bucket_name=NATS_NAMESPACE,
            file_key=file_key,
            file_name=file_name,
            target_path=target_path,
            timeout=timeout,
            overwrite=overwrite,
        )

    @staticmethod
    def _normalize_target_path(target_path: str, os_type: str | None) -> str:
        if os_type != OSType.WINDOWS:
            return target_path
        return str(target_path).replace("\\", "/")

    def download_to_manual_target(
        self,
        file_item: dict,
        target_id: int,
        target_path: str,
        timeout: int,
        overwrite: bool,
        *,
        execution: JobExecution | None = None,
        target_obj: Target | None = None,
    ):
        if target_obj is None:
            if execution is not None:
                target_obj = self._load_manual_targets_for_execution(execution, [target_id])[0]
            else:
                target_obj = Target.objects.filter(id=target_id).first()
        if target_obj and target_obj.os_type == OSType.WINDOWS and target_obj.driver == ExecutorDriver.ANSIBLE:
            normalized_target_path = self._normalize_target_path(target_path, target_obj.os_type)
            return self._download_to_windows_via_ansible(target_obj, [file_item], normalized_target_path, timeout, overwrite, execution=execution)

        if target_obj and target_obj.os_type == OSType.WINDOWS and target_obj.credential_source == CredentialSource.MANUAL:
            self._reject_unconfigured_manual(target_obj)
            ssh_creds = {
                "host": target_obj.ip,
                "username": target_obj.winrm_user,
                "password": self.decrypt_password(target_obj.winrm_password),
                "private_key": None,
                "port": target_obj.winrm_port,
                "node_id": target_obj.node_id,
            }
        else:
            ssh_creds = self._build_ssh_credentials(target_obj, execution=execution) if target_obj else {}
        if not ssh_creds:
            raise ValueError(f"无法获取目标凭据: target_id={target_id}")

        normalized_target_path = self._normalize_target_path(target_path, target_obj.os_type if target_obj else None)

        if target_obj and target_obj.driver == ExecutorDriver.ANSIBLE:
            if not target_obj.cloud_region_id:
                raise ValueError(f"目标缺少云区域配置: target_id={target_id}")
            instance_id = self._get_ansible_node(target_obj.cloud_region_id)
        else:
            instance_id = ssh_creds["node_id"]

        prepared_key = (instance_id, normalized_target_path)
        if prepared_key not in self._prepared_manual_dirs:
            self.prepare_manual_directory(instance_id, normalized_target_path, target_obj.os_type if target_obj else None, ssh_creds, timeout)
            self._prepared_manual_dirs.add(prepared_key)
        return self.download_to_remote(instance_id, file_item, normalized_target_path, ssh_creds, timeout, overwrite)

    @staticmethod
    def prepare_manual_directory(instance_id, path, os_type, ssh_creds, timeout):
        windows = str(os_type).lower() == OSType.WINDOWS or (len(path) > 2 and path[1] == ":")
        if windows:
            quoted = path.replace("'", "''")
            command = f"powershell.exe -NoProfile -NonInteractive -Command \"[void][IO.Directory]::CreateDirectory('{quoted}')\""
        else:
            command = f"mkdir -p -- {shlex.quote(path)}"
        result = call_target_executor(
            Executor(instance_id).execute_ssh,
            command,
            ssh_creds["host"],
            ssh_creds["username"],
            password=ssh_creds.get("password"),
            private_key=ssh_creds.get("private_key"),
            passphrase=ssh_creds.get("passphrase"),
            port=int(ssh_creds.get("port") or 22),
            timeout=timeout,
            protect_errors=bool(ssh_creds.get("vault")),
        )
        ok, _ = FileDistributionRunner.parse_distribution_exec_result(result)
        if not ok:
            raise ValueError("无法创建目标目录")

    def _download_to_windows_via_ansible(
        self, target_obj, files: list[dict], target_path: str, timeout: int, overwrite: bool, *, execution=None
    ) -> dict:
        if not target_obj.cloud_region_id:
            raise ValueError(f"目标缺少云区域配置: target_id={target_obj.id}")

        ansible_node_id = self._get_ansible_node(target_obj.cloud_region_id)
        executor = AnsibleExecutor(ansible_node_id)
        host_credentials = self._build_host_credentials([target_obj], execution=execution)
        task_id = f"file-dist-{target_obj.id}-{os.urandom(4).hex()}"

        protected = target_obj.credential_source == CredentialSource.CREDENTIAL
        accepted = call_target_executor(
            executor.playbook,
            protect_errors=protected,
            host_credentials=host_credentials,
            files=files,
            file_distribution={
                "bucket_name": NATS_NAMESPACE,
                "target_path": target_path,
                "overwrite": overwrite,
            },
            task_id=task_id,
            timeout=timeout,
        )
        accepted_task_id = (accepted.get("task_id") if isinstance(accepted, dict) else None) or task_id

        query_timeout = min(timeout, DEFAULT_RPC_TIMEOUT)
        start_time = time.monotonic()
        query_result = None
        poll_attempt = 0
        while True:
            poll_attempt += 1
            elapsed = time.monotonic() - start_time
            query_result = call_target_executor(executor.task_query, accepted_task_id, timeout=query_timeout, protect_errors=protected)
            if not isinstance(query_result, dict):
                raise ValueError("Ansible 文件分发返回结果格式非法")

            task_status = query_result.get("status")
            if task_status in {"success", "failed", "callback_failed"}:
                break

            elapsed = time.monotonic() - start_time
            if elapsed >= timeout:
                raise ValueError("Ansible 文件分发任务未完成" if protected else f"Ansible 文件分发任务未完成: status={task_status}")

            # 直接调用仍在本函数内等待。Celery run() 不会把 Windows Ansible 目标送进这里。
            if hasattr(self, "execution_id") and self.is_cancelled(self.execution_id):
                raise ValueError("任务已取消，停止等待 Ansible 文件分发结果")

            time.sleep(ANSIBLE_TASK_POLL_INTERVAL)

        if not isinstance(query_result, dict):
            raise ValueError("Ansible 文件分发返回结果格式非法")

        task_status = query_result.get("status")
        if task_status not in {"success", "failed", "callback_failed"}:
            raise ValueError(f"Ansible 文件分发任务未完成: status={task_status}")

        task_result = query_result.get("result", {})
        if not isinstance(task_result, dict):
            raise ValueError("Ansible 文件分发返回结果格式非法")

        host_results = task_result.get("result")
        failed_hosts = (
            [item for item in host_results if isinstance(item, dict) and item.get("status") != "success"] if isinstance(host_results, list) else []
        )
        succeeded = not failed_hosts and task_result.get("success") is True
        if protected:
            return {"success": succeeded, "error": "" if succeeded else "执行器文件分发失败"}
        task_error = str(task_result.get("error") or "")

        if isinstance(host_results, list):
            error_messages = [str(item.get("error_message") or item.get("stderr") or "") for item in failed_hosts]
            return {
                "success": succeeded,
                "result": host_results,
                "error": "\n".join([msg for msg in error_messages if msg]) or task_error,
            }

        return {
            "success": task_result.get("success") is True,
            "result": task_result.get("result", ""),
            "error": task_error,
        }

    @staticmethod
    def get_cloud_region_name(cloud_region_id: int) -> str:
        if not apps.is_installed("apps.node_mgmt"):
            raise ValueError("云区域查询需要安装节点管理模块")
        from apps.node_mgmt.models import CloudRegion

        region = CloudRegion.objects.filter(id=cloud_region_id).first()
        if not region or not region.name:
            raise ValueError(f"云区域 {cloud_region_id} 不存在或名称为空")
        return region.name

    @staticmethod
    def download_to_remote(
        instance_id: str,
        file_item: dict,
        target_path: str,
        ssh_creds: dict,
        timeout: int,
        overwrite: bool,
    ) -> dict:
        has_password = bool(ssh_creds.get("password"))
        has_private_key = bool(ssh_creds.get("private_key"))
        if not has_password and not has_private_key:
            raise ValueError("目标缺少认证信息，需要密码或私钥")

        executor = Executor(instance_id)
        result = call_target_executor(
            executor.download_to_remote,
            protect_errors=bool(ssh_creds.get("vault")),
            bucket_name=NATS_NAMESPACE,
            file_key=file_item.get("file_key", ""),
            file_name=file_item.get("name", ""),
            target_path=target_path,
            host=ssh_creds["host"],
            username=ssh_creds["username"],
            password=ssh_creds["password"],
            private_key=ssh_creds["private_key"],
            passphrase=ssh_creds.get("passphrase"),
            timeout=timeout,
            port=ssh_creds["port"],
            overwrite=overwrite,
            fast_fail=True,
            with_status=True,
        )

        if ssh_creds.get("vault"):
            if isinstance(result, dict) and result.get("success") is True:
                return {"success": True}
            return {"success": False, "error": "执行器文件分发失败"}
        return result

    @staticmethod
    def summarize_distribution_result(result: dict, success: bool, files: list, target_path: str) -> None:
        errors = [f"{fr['file_name']}: {fr['error']}" for fr in result["file_results"] if not fr["success"]]
        raw_error_message = "\n".join(errors) if errors else result.get("error_message", "")
        error_message = FileDistributionRunner.normalize_executor_error(raw_error_message, "文件分发失败") if raw_error_message else ""
        stdout_message = f"分发 {len(files)} 个文件到 {target_path}"
        if any(f.get("source_kind") == "target" for f in files):
            written = sum(1 for f in result["file_results"] if f.get("success") and not f.get("skipped"))
            stdout_message = f"分发 {written} 个文件到 {target_path}"
        if not success and error_message:
            stdout_message = f"NATS接口调用超时: {error_message}" if "RPC request timeout" in error_message else error_message

        result["status"] = ExecutionStatus.SUCCESS if success else ExecutionStatus.FAILED
        result["stdout"] = stdout_message
        result["stderr"] = error_message
        result["exit_code"] = 0 if success else 1
        result["error_message"] = error_message
        result["finished_at"] = timezone.now().isoformat()

    @staticmethod
    def parse_distribution_exec_result(exec_result) -> tuple[bool, str]:
        if isinstance(exec_result, str):
            if "successfully" in exec_result.lower() or "success" in exec_result.lower() or exec_result == "":
                return True, ""
            return False, FileDistributionRunner.normalize_executor_error(exec_result, "文件分发失败")

        if isinstance(exec_result, dict):
            success_flag = exec_result.get("success")
            code = exec_result.get("code")
            result_text = str(exec_result.get("result", "")).lower()
            if success_flag is True:
                return True, ""
            if code is not None and code != 0:
                return False, FileDistributionRunner.normalize_executor_error(exec_result, f"文件分发失败，code={code}")
            if success_flag is False:
                return False, FileDistributionRunner.normalize_executor_error(exec_result, "文件分发失败")
            if "failed" in result_text or "error" in result_text:
                return False, FileDistributionRunner.normalize_executor_error(exec_result, "文件分发失败")
            return True, ""

        return False, f"未知响应类型: {type(exec_result)}"
