"""把技能包的 Python 依赖装进该包自己的目录，并在下次复用。"""

from __future__ import annotations

import ast
import hashlib
import os
import subprocess
import sys
from pathlib import Path

_MARKER = ".manifest-sha256"


def ensure_skill_deps(package_root: Path, deps_dir: Path, *, runner=None) -> bool:
    """有清单才安装。清单未变时不再安装。返回这次是否执行了安装。"""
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
    ensure_skill_deps(package_root, deps_dir)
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
        command = [sys.executable, "-m", "pip", "install", "--target", str(deps_dir), "-r", str(requirements)]
    elif pyproject.is_file():
        source = pyproject.read_bytes()
        command = [sys.executable, "-m", "pip", "install", "--target", str(deps_dir), str(package_root)]
    else:
        return None, ""
    return command, hashlib.sha256(source).hexdigest()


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
