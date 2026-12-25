"""Materialize authorized skills and publish completed presentations."""

from __future__ import annotations

import asyncio

from asgiref.sync import sync_to_async

from apps.opspilot.metis.llm.chain.entity import ExtraConfig
from apps.opspilot.services.ppt_master_runtime import (
    begin_ppt_run,
    discard_ppt_run,
    is_ppt_master_package,
    message_continues_ppt,
    publish_latest_export,
    request_message,
    turn_uses_ppt,
)
from apps.opspilot.services.skill_package.runtime import hydrate_skill_packages, normalize_skill_packages, prefer_external_skill_packages


class SkillSandboxMixin:
    """Configure the local task workspace and publish skill artifacts."""

    def _build_skill_backend_and_sources(self, graph_request, packages=None, *, sandbox=None):
        """Materialize skills in the same local workspace used by Python and Shell."""
        from apps.opspilot.services.python_sandbox.runtime import SandboxUnavailable
        from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

        if packages is None:
            packages = self._resolve_skill_packages(graph_request)
        if not packages:
            return None, [], None
        if sandbox is None:
            raise SandboxUnavailable("技能执行需要任务工作区")
        params, secrets = self._load_skill_package_runtime_params(graph_request, packages)
        ppt_workspace = begin_ppt_run(graph_request) if turn_uses_ppt(packages) else None
        try:
            backend = LocalSkillBackend(sandbox, params_by_package=params, secret_values=secrets, ppt_workspace=ppt_workspace)
            for package in packages:
                from apps.opspilot.services.python_sandbox.provisioning import materialize_local_skill

                materialize_local_skill(package, sandbox)
                from apps.opspilot.services.skill_package.materializer import sanitize_skill_name
                from apps.opspilot.utils.skill_package_params import format_skillenv

                name = sanitize_skill_name(package.get("package_id") or package.get("name"))
                if params.get(name):
                    sandbox.write_workspace_file(f"{sandbox.workspace}/skills/{name}/.skillenv", format_skillenv(params[name]).encode())
            backend.set_packages(packages)
        except BaseException:
            if ppt_workspace is not None:
                discard_ppt_run(graph_request)
            raise
        return backend, ["/skills/"], str(ppt_workspace) if ppt_workspace else None

    @staticmethod
    async def _publish_ppt_master_export(graph_request, prior_filenames, config=None, sandbox=None) -> None:
        if sandbox is not None:
            from apps.opspilot.services.ppt_master_runtime import current_ppt_run, materialize_ppt_export

            workspace = current_ppt_run(graph_request)
            if workspace is not None:
                status = await asyncio.to_thread(materialize_ppt_export, sandbox, workspace)
                if status == "exported":
                    graph_request._ppt_export_ready = True
                    graph_request._ppt_user_notice = ""
                elif not str(getattr(graph_request, "_ppt_user_notice", "") or ""):
                    notice = "页面已经写好，但导出没有生成 pptx。" if status == "compile_failed" else "页面 SVG 没有写出来，所以没有导出 pptx。"
                    graph_request._ppt_user_notice = notice
                if status != "exported":
                    return
        # 登记附件会写数据库。ASGI 请求里直接调用会抛 SynchronousOnlyOperation，下载卡片就出不来。
        scope = (config or {}).get("configurable", {})
        filename = await sync_to_async(publish_latest_export, thread_sensitive=True)(graph_request, prior_filenames, configurable=scope)
        event = getattr(graph_request, "_ppt_download_event", None)
        if not filename or not isinstance(event, dict) or config is None:
            return
        emit = config["configurable"].get("pi_emit")
        if emit:
            await emit("report_file_download", event)

    @classmethod
    def _load_skill_package_runtime_params(cls, graph_request, packages) -> tuple[dict, list]:
        """解密技能包参数并映射到沙箱目录名。明文只留在本进程内存。"""
        from apps.opspilot.utils.skill_package_params import map_params_to_skill_dirs, resolve_package_params

        ec = ExtraConfig.from_raw(getattr(graph_request, "extra_config", None))
        overlay = getattr(ec, "skill_package_params_overlay", None)
        skill_id = getattr(ec, "skill_id", None)

        params_by_id, secrets_by_id = resolve_package_params(skill_id, overlay=overlay)
        return map_params_to_skill_dirs(packages, params_by_id, secrets_by_id)

    @staticmethod
    def _resolve_skill_packages(graph_request) -> list:
        """从 request.extra_config 解析本轮技能包。外部对得上时不装载内置包。"""
        ec = ExtraConfig.from_raw(getattr(graph_request, "extra_config", None))
        message = request_message(graph_request)
        continuing = message and message_continues_ppt(message)
        pool = (ec.enabled_skill_packages or ec.matched_skill_packages) if continuing else (ec.matched_skill_packages or ec.enabled_skill_packages)
        if not pool:
            return []
        hydrated = hydrate_skill_packages(normalize_skill_packages(pool))
        if continuing:
            return [item for item in hydrated if is_ppt_master_package(item)] or hydrated
        return prefer_external_skill_packages(hydrated, message) if message else hydrated
