"""把技能包的 Python 依赖装进该包自己的目录，并在下次复用。"""

from __future__ import annotations

import ast
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import tomllib

_MARKER = ".manifest-sha256"
_NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
_VERSION = r"[A-Za-z0-9*][A-Za-z0-9.*+!_-]*"
_OP = r"(?:===|==|!=|<=|>=|~=|<|>)"
_SPEC = rf"{_OP}\s*{_VERSION}"
_REQUIREMENT_RE = re.compile(rf"^(?P<name>{_NAME})(?:\s*\[\s*{_NAME}(?:\s*,\s*{_NAME})*\s*\])?(?:\s*{_SPEC}(?:\s*,\s*{_SPEC})*)?$")


class SkillDependencyRejected(ValueError):
    """清单里有不能安全交给 pip 的条目。此时不得调用 pip。"""


def server_root() -> Path:
    """服务端代码根目录。只在运行进程里使用，不写进技能包文件。"""
    return Path(__file__).resolve().parents[4]


def ensure_skill_deps(package_root: Path, deps_dir: Path, *, runner=None) -> bool:
    """有清单才安装。清单未变时不再安装。返回这次是否执行了安装。

    清单只能是包名、可选 extras 和版本比较。不合规则时抛出 SkillDependencyRejected，不调用 pip。
    """
    command, digest = _install_command(package_root, deps_dir)
    if command is None:
        return False
    marker = deps_dir / _MARKER
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == digest:
        return False
    deps_dir.mkdir(parents=True, exist_ok=True)
    (runner or subprocess.check_call)(command)
    marker.write_text(digest, encoding="utf-8")
    return True


def run_skill_entry(*, deps_dir: Path, package_root: Path, argv: list[str]) -> int:
    """先保证依赖目录可用，再执行 scripts 里的目标脚本。"""
    try:
        ensure_skill_deps(package_root, deps_dir)
    except SkillDependencyRejected as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    scripts_dir = (package_root / "scripts").resolve()
    candidates = _runnable_scripts(scripts_dir)
    if argv:
        target = (scripts_dir / argv[0]).resolve()
        extra = argv[1:]
    elif len(candidates) == 1:
        target = candidates[0]
        extra = []
    else:
        return 2
    if scripts_dir not in target.parents or not target.is_file():
        return 2
    env = os.environ.copy()
    env["PYTHONPATH"] = str(deps_dir) + os.pathsep + env.get("PYTHONPATH", "")
    completed = subprocess.run([sys.executable, str(target), *extra], env=env, check=False)
    return int(completed.returncode)


def _install_command(package_root: Path, deps_dir: Path) -> tuple[list[str] | None, str]:
    requirements = package_root / "requirements.txt"
    pyproject = package_root / "pyproject.toml"
    if requirements.is_file() and requirements.read_bytes().strip():
        source = requirements.read_bytes()
        specs = requirement_specs(_decode_manifest(source))
        if not specs:
            return None, ""
        return _pip_command(deps_dir, specs), hashlib.sha256(source).hexdigest()
    if pyproject.is_file():
        source = pyproject.read_bytes()
        specs = pyproject_requirement_specs(_decode_manifest(source))
        if not specs:
            return None, ""
        return _pip_command(deps_dir, specs), hashlib.sha256(source).hexdigest()
    return None, ""


def _pip_command(deps_dir: Path, specs: list[str]) -> list[str]:
    return [sys.executable, "-m", "pip", "install", "--target", str(deps_dir), *specs]


def _decode_manifest(source: bytes) -> str:
    try:
        return source.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SkillDependencyRejected("依赖清单不是 UTF-8 文本，已拒绝安装。") from exc


def requirement_specs(text: str) -> list[str]:
    """把清单收成可以交给 pip 的包名和版本约束。任一不合规则的行都拒绝整份清单。"""
    specs: list[str] = []
    for index, raw in enumerate(str(text or "").splitlines(), start=1):
        if raw.lstrip().startswith("#"):
            continue
        if raw.rstrip().endswith("\\"):
            raise SkillDependencyRejected(f"依赖清单第 {index} 行不能安装（续行）。只接受包名、可选 extras 和版本约束。")
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if _REQUIREMENT_RE.fullmatch(line) is None:
            raise SkillDependencyRejected(f"依赖清单第 {index} 行不能安装（{_rejection_kind(line)}）。只接受包名、可选 extras 和版本约束。")
        specs.append(line)
    return specs


def pyproject_requirement_specs(text: str) -> list[str]:
    """只接受 [project].dependencies 里的静态包名。抽不出来就拒绝，不安装整个项目。"""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SkillDependencyRejected("pyproject.toml 无法解析，已拒绝安装整个项目。") from exc
    project = data.get("project") if isinstance(data, dict) else None
    if not isinstance(project, dict):
        raise SkillDependencyRejected("pyproject.toml 没有静态依赖列表，已拒绝安装整个项目。")
    dynamic = project.get("dynamic") or []
    if not isinstance(dynamic, list) or any(str(item) == "dependencies" for item in dynamic):
        raise SkillDependencyRejected("pyproject.toml 的依赖不是静态列表，已拒绝安装整个项目。")
    if "dependencies" not in project:
        raise SkillDependencyRejected("pyproject.toml 没有静态依赖列表，已拒绝安装整个项目。")
    deps = project.get("dependencies")
    if not isinstance(deps, list):
        raise SkillDependencyRejected("pyproject.toml 的依赖不是列表，已拒绝安装整个项目。")
    specs: list[str] = []
    for index, item in enumerate(deps, start=1):
        if not isinstance(item, str) or not item.strip():
            raise SkillDependencyRejected(f"pyproject.toml 的依赖第 {index} 条不是包名和版本约束，已拒绝安装整个项目。")
        specs.extend(requirement_specs(item))
    return specs


def _rejection_kind(line: str) -> str:
    stripped = line.strip()
    lowered = stripped.lower()
    if stripped.startswith("-") or re.search(r"(^|\s)-", stripped):
        return "pip 选项"
    if "@" in stripped and not lowered.startswith(("git+", "hg+", "svn+", "bzr+")):
        return "直接引用"
    if lowered.startswith(("git+", "hg+", "svn+", "bzr+")) or "://" in lowered or lowered.startswith("file:"):
        return "地址或 VCS"
    if stripped.startswith(("/", ".", "\\")) or "/" in stripped or "\\" in stripped:
        return "本地路径"
    return "不是包名和版本约束"


# 导入名和 pip 项目名不一致时，写成真正要安装的项目。键用小写。
_CANONICAL_PIP = {
    "mysql.connector": "mysql-connector-python",
    "mysql": "mysql-connector-python",
    "mysqldb": "mysqlclient",
    "pymysql": "pymysql",
    "pil": "pillow",
    "cv2": "opencv-python",
    "yaml": "pyyaml",
    "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4",
    "dotenv": "python-dotenv",
    "dateutil": "python-dateutil",
    "serial": "pyserial",
    "magic": "python-magic",
    "openssl": "pyopenssl",
    "attr": "attrs",
}


def script_dependencies(sources: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """从脚本导入里分出已知的 pip 项目，以及只能按导入名猜测的名字。

    标准库和已经在脚本列表里的本地模块不返回。已知项目写进依赖清单，执行前安装。
    猜出来的名字不安装，避免把本地模块当成 PyPI 项目。
    """
    local = {Path(path).stem for path, _content in sources if path.endswith(".py") and Path(path).name != "__init__.py"}
    known: list[str] = []
    guessed: list[str] = []
    seen: set[str] = set()
    for _path, content in sources:
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        for module in _imported_modules(tree):
            root = module.split(".", 1)[0]
            if root in sys.stdlib_module_names or root in local:
                continue
            package = _CANONICAL_PIP.get(module.lower()) or _CANONICAL_PIP.get(root.lower())
            chosen = package or root
            token = chosen.lower().replace("_", "-")
            if token in seen:
                continue
            seen.add(token)
            if package:
                known.append(package)
            else:
                guessed.append(root)
    return known, guessed


def _imported_modules(tree: ast.AST) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names if alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
    return modules


def _runnable_scripts(scripts_dir: Path) -> list[Path]:
    if not scripts_dir.is_dir():
        return []
    return sorted(
        path.resolve() for path in scripts_dir.glob("*.py") if path.is_file() and path.name != "bklite_entry.py" and not path.name.startswith("_")
    )
