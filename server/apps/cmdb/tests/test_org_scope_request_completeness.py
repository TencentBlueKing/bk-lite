"""CMDB 与告警中心：实例方法若需要 request，类上的调用必须把 request 传进去。"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
CALL_ROOTS = [
    ROOT / "server/apps/cmdb",
    ROOT / "server/apps/alerts",
    ROOT / "enterprise/server/apps/cmdb_enterprise",
    ROOT / "enterprise/server/apps/alerts_enterprise",
]
DEF_ROOTS = [
    ROOT / "server/apps",
    ROOT / "enterprise/server/apps",
]


def _python_files(root: Path):
    if not root.exists():
        return []
    files = []
    for path in root.rglob("*.py"):
        if "migrations" in path.parts or "tests" in path.parts or path.name == "tests.py":
            continue
        files.append(path)
    return files


def _method_index():
    methods = {}

    class Collector(ast.NodeVisitor):
        def __init__(self):
            self.stack = []

        def visit_ClassDef(self, node):
            self.stack.append(node.name)
            methods.setdefault(node.name, {})
            self.generic_visit(node)
            self.stack.pop()

        def visit_FunctionDef(self, node):
            self._record(node)

        def visit_AsyncFunctionDef(self, node):
            self._record(node)

        def _record(self, node):
            if not self.stack:
                return
            decorators = []
            for item in node.decorator_list:
                if isinstance(item, ast.Name):
                    decorators.append(item.id)
                elif isinstance(item, ast.Attribute):
                    decorators.append(item.attr)
            if "staticmethod" in decorators or "classmethod" in decorators:
                return
            args = [arg.arg for arg in node.args.args]
            if not args or args[0] != "self":
                return
            params = args[1:]
            default_count = len(node.args.defaults)
            required = params[: len(params) - default_count] if default_count else list(params)
            if "request" not in required:
                return
            methods[self.stack[-1]][node.name] = required

    for root in DEF_ROOTS:
        for path in _python_files(root):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except SyntaxError:
                continue
            Collector().visit(tree)
    return methods


def _unbound_request_calls(methods):
    hits = []

    class Caller(ast.NodeVisitor):
        def __init__(self, path):
            self.path = path

        def visit_Call(self, node):
            func = node.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                required = methods.get(func.value.id, {}).get(func.attr)
                if required is not None and len(node.args) <= len(required) and not node.keywords:
                    first = node.args[0].id if node.args and isinstance(node.args[0], ast.Name) else None
                    if first not in {"self", "cls"}:
                        hits.append(f"{self.path}:{node.lineno} {func.value.id}.{func.attr}")
            self.generic_visit(node)

    for root in CALL_ROOTS:
        for path in _python_files(root):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except SyntaxError:
                continue
            Caller(path).visit(tree)
    return hits


def test_cmdb_and_alerts_pass_request_on_instance_methods():
    hits = _unbound_request_calls(_method_index())
    assert hits == []
