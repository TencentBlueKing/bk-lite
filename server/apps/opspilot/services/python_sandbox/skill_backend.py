"""Run skill scripts with per-package dependencies and credentials."""

from __future__ import annotations

import importlib.util
import re
import shlex
from pathlib import Path

from apps.opspilot.services.ppt_master_runtime import is_ppt_master_package, ppt_pages_missing_reason, ppt_probe_reason, workspace_has_svg_pages
from apps.opspilot.services.python_sandbox.runtime import ExecuteResponse, SandboxUnavailable
from apps.opspilot.services.python_sandbox.virtual_paths import virtualize_text
from apps.opspilot.services.skill_executor.shell_guard import extract_skill_names_from_text
from apps.opspilot.services.skill_package.skill_deps import SkillDependencyRejected, requirement_specs, script_dependencies, server_root


class LocalSkillBackend:
    """Skill commands and file operations use the same sandbox as Python."""

    def __init__(self, sandbox, *, params_by_package=None, secret_values=None, ppt_workspace=None):
        self.sandbox = sandbox
        self._params_by_package = params_by_package or {}
        self._ppt_workspace = str(ppt_workspace) if ppt_workspace else ""
        self._packages = {}
        self._installed = set()
        self._secrets = [value for value in (secret_values or []) if value]

    def execute(self, command: str, *, timeout: int | None = None):
        # Skill manifests conventionally refer to /skills; both aliases point
        # into this task's local workspace.
        # 1) re.sub string repl interprets backslashes, so C:\Users\... raises
        #    "bad escape \U". Use a callable repl.
        # 2) sh -c also eats backslashes in unquoted paths. Prefer forward
        #    slashes so Git Bash on Windows keeps C:/Users/... intact.
        if self._ppt_workspace:
            reason = ppt_probe_reason(command) or ppt_pages_missing_reason(
                command,
                has_pages=workspace_has_svg_pages(Path(self.sandbox.workspace) / "ppt-workspace"),
            )
            if reason:
                return ExecuteResponse(output=reason, exit_code=126, truncated=False)
        workspace = self.sandbox.workspace.replace("\\", "/")
        skills_root = workspace + "/skills"
        ppt_root = workspace + "/ppt-workspace"
        command = re.sub(r"(?<![\w/.-])/skills(?=/|(?=[\s'\"]|$))", lambda _m: skills_root, command)
        command = re.sub(r"(?<![\w/.-])/ppt-workspace(?=/|[\s\'\"]|$)", lambda _m: ppt_root, command)
        if self._ppt_workspace:
            command = command.replace(self._ppt_workspace, ppt_root)
            command = command.replace(self._ppt_workspace.replace("\\", "/"), ppt_root)
        names = extract_skill_names_from_text(command, skills_root)
        for name in names:
            self._install_dependencies(name)
        env = self._params_by_package.get(names[0], {}) if len(names) == 1 else {}
        if not isinstance(env, dict):
            env = {}
        else:
            env = dict(env)
        if "bklite_entry.py" in command:
            env.update(self._entry_runtime_env(names))
        if self._ppt_workspace:
            # Relative project paths in the skill scripts resolve from the shell cwd, which is the sandbox root.
            command = "cd " + shlex.quote(ppt_root) + " && " + command
        result = self.sandbox.execute_command(command, timeout=timeout if timeout is not None else 120, env=env)
        result.output = self.redact(virtualize_text(result.output, self.sandbox.workspace))
        return result

    def redact(self, text: str) -> str:
        for secret in sorted(self._secrets, key=len, reverse=True):
            text = text.replace(secret, "***")
        return text

    def set_packages(self, packages):
        from apps.opspilot.services.skill_package.materializer import sanitize_skill_name

        self._packages = {sanitize_skill_name(p.get("package_id") or p.get("name")): p for p in packages if isinstance(p, dict)}

    def _install_dependencies(self, name):
        if name in self._installed or name not in self._packages:
            return
        package = self._packages[name]
        # ppt-master 的 requirements.txt 是可选重依赖。平台导出不走这次 pip，装失败会把 execute 拖到工具超时。
        if is_ppt_master_package(package):
            self._installed.add(name)
            return
        root = shlex.quote(f"{self.sandbox.workspace}/skills/{name}")
        declared = package.get("required_python_packages") or []
        installer = "python -m pip install" if importlib.util.find_spec("pip") else 'uv pip install --target "$PIP_TARGET"'
        commands = [f"if [ -f {root}/package.json ]; then cd {root} && npm install; fi"]
        specs = self._requirement_specs(name)
        if specs:
            commands.insert(0, installer + " " + " ".join(shlex.quote(spec) for spec in specs))
        if declared:
            commands.append(installer + " " + " ".join(shlex.quote(str(dep)) for dep in declared))
        for package_name in self._script_installs(name):
            commands.append(f"{installer} {shlex.quote(package_name)}")
        result = self.sandbox.execute_command(" && ".join(commands), timeout=120)
        if result.exit_code:
            raise SandboxUnavailable("技能依赖安装失败，请检查沙箱网络和依赖声明")
        self._installed.add(name)

    def _entry_runtime_env(self, names: list[str]) -> dict[str, str]:
        """把依赖目录和导入根交给入口进程。这些路径不写进技能包文件。"""
        env = {"BKLITE_SERVER_ROOT": str(server_root())}
        if len(names) != 1:
            return env
        package = self._packages.get(names[0])
        extracted = package.get("extracted_root") if isinstance(package, dict) else None
        if isinstance(extracted, Path):
            env["BKLITE_SKILL_DEPS"] = str(extracted.parent / "deps")
        return env

    def _requirement_specs(self, name: str) -> list[str]:
        """沙箱里的 requirements.txt 先收成包名和版本约束。不合规则就不调用 pip。"""
        path = Path(self.sandbox.workspace) / "skills" / name / "requirements.txt"
        if not path.is_file():
            return []
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise SandboxUnavailable("技能依赖清单无法读取") from exc
        if not text.strip():
            return []
        try:
            return requirement_specs(text)
        except SkillDependencyRejected as exc:
            raise SandboxUnavailable(str(exc)) from exc

    def _script_installs(self, name: str) -> list[str]:
        """脚本里能对应到 pip 项目、且清单未声明的依赖。本地模块名不在这里安装。"""
        root = Path(self.sandbox.workspace) / "skills" / name
        sources: list[tuple[str, str]] = []
        scripts = root / "scripts"
        if scripts.is_dir():
            for path in scripts.rglob("*.py"):
                if path.name == "bklite_entry.py" or path.name.startswith("_"):
                    continue
                try:
                    sources.append((path.as_posix(), path.read_text(encoding="utf-8")))
                except (OSError, UnicodeError):
                    continue
        known, _guessed = script_dependencies(sources)
        declared: set[str] = set()
        requirements = root / "requirements.txt"
        if requirements.is_file():
            try:
                text = requirements.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                text = ""
            for raw in text.splitlines():
                line = raw.split("#", 1)[0].strip()
                token = line.split(";", 1)[0].split("[", 1)[0].strip().lower().replace("_", "-")
                for mark in ("=", "<", ">", "!", "~"):
                    token = token.split(mark, 1)[0]
                if token:
                    declared.add(token)
        return [package_name for package_name in known if package_name.lower().replace("_", "-") not in declared]
