"""Materialize bounded skill packages directly into the run's local directory."""

from pathlib import Path

from apps.opspilot.services.skill_package.materializer import materialize_skill_package

from .runtime import SandboxUnavailable


class _WorkspaceWriter:
    def __init__(self, sandbox):
        self.sandbox = sandbox
        self.size = 0
        self.count = 0

    def write(self, path, content):
        self.upload_files([(path, content.encode("utf-8"))])

    def upload_files(self, files):
        for path, data in files:
            self.size += len(data)
            self.count += 1
            if self.size > 128 * 1024 * 1024 or self.count > 20000:
                raise SandboxUnavailable("技能包超过工作区传输限制")
            self.sandbox.write_workspace_file(path, data)

    def chmod(self, path, mode):
        self.sandbox._file_path(path).chmod(mode)


def materialize_local_skill(package, sandbox):
    writer = _WorkspaceWriter(sandbox)
    return materialize_skill_package(package, writer, skills_root=str(Path(sandbox.workspace) / "skills"))
