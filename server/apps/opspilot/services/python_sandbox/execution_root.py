"""Private Linux filesystem for local execution. Only a server-selected runtime is trusted."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import secrets
import shutil
import stat
import sys
import tempfile
from pathlib import Path


def _trusted(path: Path):
    meta = path.lstat()
    if meta.st_uid or meta.st_mode & 0o6022 or not (stat.S_ISREG(meta.st_mode) or stat.S_ISDIR(meta.st_mode)):
        raise PermissionError("运行时必须由系统提供，且对执行用户只读")


def _link_runtime(source, dest):
    _trusted(Path(source))
    os.link(source, dest, follow_symlinks=False)


class ExecutionRoot:
    def __init__(self, template: str, export=None):
        if sys.platform != "linux" or os.geteuid() != 0:
            raise PermissionError("无法建立独立执行身份")
        import pwd

        source = Path(template)
        if not source.is_absolute() or ".." in source.parts:
            raise PermissionError("运行时路径无效")
        for parent in (*source.parents, source):
            _trusted(parent)
        for directory, names, files in os.walk(source):
            for name in names:
                _trusted(Path(directory) / name)
        self.uid = 100000000 + secrets.randbelow(1000000000)
        try:
            pwd.getpwuid(self.uid)
        except KeyError:
            pass
        else:
            raise PermissionError("执行身份已分配")
        # Exclusive creation reserves the numeric identity across worker processes.
        self.base = Path(tempfile.gettempdir()).resolve() / f"opspilot-run-{self.uid}"
        self.base.mkdir(mode=0o700)
        try:
            self.root = self.base / "root"
            shutil.copytree(source, self.root, copy_function=_link_runtime, symlinks=True)
            self.root.chmod(0o755)
            binaries = self.root / "usr/local/bin"
            for name in ("python", "python3"):
                if not (binaries / name).exists():
                    (binaries / name).symlink_to("python3.12")
            if export is not None:
                self._stage_export(*export)
            self.work = self.root / "work"
            self.work.mkdir(mode=0o700)
            os.chown(self.work, self.uid, self.uid)
            # Existing skill scripts use absolute workspace paths.
            alias = self.root / self.work.relative_to("/")
            alias.parent.mkdir(parents=True, exist_ok=True)
            alias.symlink_to("/work")
        except BaseException:
            self.close()
            raise

    def _stage_export(self, directory: Path, manifest: dict[str, str]):
        # The calling service supplies the authenticated export, never the tool payload.
        if directory.parent != Path("/var/tmp") or directory.name in ("", ".", "..") or not manifest:
            raise PermissionError("授权导出目录无效")
        dest = self.root / directory.relative_to("/")
        dest.mkdir(parents=True, mode=0o755)
        fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        try:
            owner = os.fstat(fd)
            if owner.st_uid != 0 or owner.st_mode & 0o022:
                raise PermissionError("导出目录不受信任")
            total = 0
            for name, expected in manifest.items():
                if name in ("", ".", "..") or name != Path(name).name:
                    raise PermissionError("导出文件名无效")
                info = hashlib.sha256()
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as inp, (dest / name).open("xb") as out:
                    meta = os.fstat(inp.fileno())
                    if not stat.S_ISREG(meta.st_mode) or meta.st_uid or meta.st_mode & 0o022:
                        raise PermissionError("导出文件不受信任")
                    while block := inp.read(1 << 20):
                        total += len(block)
                        if total > 256 << 20:
                            raise PermissionError("导出超过单次任务限制")
                        info.update(block)
                        out.write(block)
                    if info.hexdigest() != expected:
                        raise PermissionError("导出摘要不匹配")
                    os.fchmod(out.fileno(), 0o444)
        finally:
            os.close(fd)

    def close(self):
        shutil.rmtree(self.base)

    def write_file(self, target: Path, data: bytes):
        flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
        directory = os.open(self.work, flags)
        try:
            for name in target.relative_to(self.work).parts[:-1]:
                try:
                    os.mkdir(name, 0o700, dir_fd=directory)
                except FileExistsError:
                    created = False
                else:
                    created = True
                child = os.open(name, flags, dir_fd=directory)
                os.close(directory)
                directory = child
                if created:
                    os.fchown(directory, self.uid, self.uid)
            temporary = ".incoming-" + secrets.token_hex(16)
            output = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            try:
                with os.fdopen(output, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fchown(stream.fileno(), self.uid, self.uid)
                os.replace(temporary, target.name, src_dir_fd=directory, dst_dir_fd=directory)
            finally:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except FileNotFoundError:
                    pass
        finally:
            os.close(directory)

    def command(self, args, env):
        child = list(args)
        child[0] = "/usr/local/bin/python3.12" if child[0] == sys.executable else "/bin/sh"
        env = dict(env, LD_LIBRARY_PATH="/usr/local/lib", PATH=f"{self.work}/.local/bin:{self.work}/.packages/bin:/usr/local/bin:/bin:/usr/bin")
        launch = [sys.executable, "-IBS", __file__, str(self.root), str(self.uid), *child]
        return launch, {"OPSPILOT_CHILD_ENV": json.dumps(env)}


def _restrict():
    import ctypes as c

    lib = c.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_rule_add.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint]
    lib.seccomp_load.argtypes = [c.c_void_p]
    lib.seccomp_release.argtypes = [c.c_void_p]
    ctx = lib.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise PermissionError("无法初始化进程限制")
    try:
        # Do not let descendants leave the process group or plant links for host file APIs.
        for name in (
            "setsid",
            "setpgid",
            "unshare",
            "setns",
            "link",
            "linkat",
            "symlink",
            "symlinkat",
            "ptrace",
            "mount",
            "umount2",
            "chroot",
            "socket",
            "socketpair",
        ):
            nr = lib.seccomp_syscall_resolve_name(name.encode())
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0):
                raise PermissionError("无法设置进程限制")
        if lib.seccomp_load(ctx):
            raise PermissionError("无法应用进程限制")
    finally:
        lib.seccomp_release(ctx)


def _start():
    import ctypes
    import resource

    root, identity, *args = sys.argv[1:]
    uid = int(identity)
    if not 100000000 <= uid < 1100000000 or args[0] not in ("/usr/local/bin/python3.12", "/bin/sh"):
        raise PermissionError("无效的执行配置")
    env = json.loads(os.environ.pop("OPSPILOT_CHILD_ENV"))
    libc = ctypes.CDLL(None)
    if libc.prctl(38, 1, 0, 0, 0) or libc.prctl(39, 0, 0, 0, 0) != 1:
        raise PermissionError("无法禁止提权")
    os.umask(0o077)
    for key, value in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_NPROC, 32), (resource.RLIMIT_FSIZE, 64 << 20)):
        resource.setrlimit(key, (value, value))
    os.setgroups([])
    # Resolve the filter library before dropping access to the host runtime.
    ctypes.CDLL("libseccomp.so.2")
    os.chroot(root)
    os.chdir("/work")
    os.setresgid(uid, uid, uid)
    os.setresuid(uid, uid, uid)
    if os.getresuid() != (uid,) * 3 or os.getresgid() != (uid,) * 3 or os.getgroups():
        raise PermissionError("执行身份不匹配")
    _restrict()
    os.execve(args[0], args, env)


if __name__ == "__main__":
    try:
        _start()
    except BaseException:
        os.write(2, b"Isolated process initialization failed\n")
        os._exit(125)
