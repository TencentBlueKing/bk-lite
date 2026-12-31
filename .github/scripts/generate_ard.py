"""Build the architecture index from source without importing Django or running app code."""

import argparse
import ast
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "docs/ard/code-index.md"


def app_imports(path):
    tree = ast.parse((ROOT / path).read_bytes(), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            names = [f"{node.module}.{alias.name}" for alias in node.names]
        else:
            continue
        for name in names:
            if name.startswith("apps."):
                yield name.split(".")[1]


def link(label, path):
    return f"[{label}](../../{path})"


def render():
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
         "--", "server/apps", "agents", "algorithms", "web", "mobile", "packages", "webchat", "deploy"],
        cwd=ROOT,
    ).decode().split("\0")
    files = {Path(f) for f in files if f and (ROOT / f).is_file()}
    paths = sorted(files)
    apps = {p.parent.name: p.parent for p in paths
            if p.match("server/apps/*/__init__.py") and len(p.parts) == 4}
    edges = {app: {} for app in apps}
    for path in paths:
        if path.parts[:2] != ("server", "apps") or path.suffix != ".py" or len(path.parts) < 4:
            continue
        app = path.parts[2]
        if app not in apps or {"tests", "migrations", "support-files", "test"} & set(path.parts):
            continue
        if path.name.startswith("test_") or path.name in {"tests.py", "conftest.py"}:
            continue
        for target in app_imports(path):
            if target in apps and target != app:
                edges[app].setdefault(target, path)

    lines = [
        "# 代码入口与模块依赖", "",
        "由 `python3 .github/scripts/generate_ard.py` 生成。请改源码后重新生成，勿手改此页。", "",
        "## Server", "",
        "模块按 `server/apps/*/__init__.py` 识别。[路由装配](../../server/urls.py)取决于已注册应用。"
        "入口列仅列出实际存在的文件。依赖列链接到一处绝对导入语句所在的源码文件，"
        "包括函数内和条件导入，排除测试、迁移及附带资源。静态导入无法证明运行顺序，也不覆盖动态装配、RPC 或消息订阅。", "",
        "| 应用 | 入口文件 | 直接导入的其他应用 |", "|---|---|---|",
    ]
    for app, folder in apps.items():
        entries = [link(name, folder / name) for name in
                   ("apps.py", "urls.py", "tasks.py", "tasks/__init__.py", "nats_api.py", "openapi_api.py")
                   if folder / name in files]
        deps = [link(name, path) for name, path in sorted(edges[app].items())]
        lines.append(f"| {link(app, folder)} | {'、'.join(entries) or '无'} | {'、'.join(deps) or '未检出'} |")

    lines.extend(["", "## 客户端、采集端、算法与部署", "",
                  "按包声明、镜像文件和部署单元索引。入口存在不代表已部署。", "",
                  "| 目录 | 构建或使用入口 |", "|---|---|"])
    packages = {}
    for path in paths:
        if path.parts[0] == "server" or len(path.parts) > 4:
            continue
        if path.name in {"pyproject.toml", "go.mod", "package.json", "Dockerfile", "Dockerfile.h5"} or (
            path.parts[0] == "deploy" and len(path.parts) == 3 and path.name == "README.md"
        ):
            packages.setdefault(path.parent, []).append(link(path.name, path))
    for folder, entries in sorted(packages.items()):
        lines.append(f"| {link(folder, folder)} | {'、'.join(entries)} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the checked-in index is stale")
    args = parser.parse_args()
    content = render()
    if args.check:
        if not OUTPUT.exists() or content != OUTPUT.read_text(encoding="utf-8"):
            raise SystemExit("代码索引已过期，请运行 python3 .github/scripts/generate_ard.py")
    else:
        OUTPUT.write_text(content, encoding="utf-8")
