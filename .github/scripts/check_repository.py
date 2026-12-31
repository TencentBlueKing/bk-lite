"""Check the shared instruction entry points, document locations and relative links."""

import argparse
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
RETIRED = ("specs/", "openspec/", "docs/superpowers/", "docs/design-docs/", "code-reviews/")
SOURCE = ("server/", "web/src/", "agents/", "algorithms/", "mobile/", "webchat/", "packages/")
TRANSIENT = re.compile(r"(?:^|[-_])(plan|implementation_summary|drift_report|test_review_recommendations)\.md$", re.I)
LOCAL = re.compile(r"(?<![\w:])/Users/[\w.-]+/|[.]codex/worktrees/|[.]cursor/worktrees/")
LINK = re.compile(r"\]\(([^()\s]+(?:\([^()\s]*\)[^()\s]*)*)\)")


def names(command, *args):
    raw = subprocess.check_output(["git", command, "-z", *args], cwd=ROOT)
    return set(raw.decode().split("\0")) - {""}


def location(path):
    if path.startswith(RETIRED + (".cursor/skills/",)) or re.match(r"server/apps/.+/docs/notes/", path):
        return "已停用的目录，请参考根 AGENTS.md"
    if path.startswith("docs/reviews/") and path.count("/") < 3:
        return "评审记录应放入 docs/reviews/<topic>/"
    if "/" not in path and path.lower().endswith(".md"):
        return "请按根 AGENTS.md 选择文档目录"
    if path.startswith(SOURCE) and TRANSIENT.search(Path(path).name):
        return "临时计划或报告请留在对话或本地输出目录"


def links(path, text):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        marker = re.match(r"^\s*(```|~~~)", line)
        if marker:
            if fence is None:
                fence = marker[1]
            elif fence == marker[1]:
                fence = None
            continue
        if fence:
            continue
        for link in LINK.findall(re.sub(r"`[^`]*`", "", line)):
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = unquote(url.path)
            base = ROOT if target.startswith("/") else (ROOT / path).parent
            resolved = (base / target.lstrip("/")).resolve()
            if not resolved.is_relative_to(ROOT) or not resolved.exists():
                yield f"{path}:{number} 无效的仓库链接 {link}"


def check(base):
    for name, target in (("AGENTS.md", "CLAUDE.md"), (".agents", ".claude")):
        entry = ROOT / name
        if not entry.is_symlink() or entry.readlink() != Path(target) or not entry.exists():
            yield f"{name} 应软链接至 {target}"

    new = names("diff", "--no-renames", "--name-only", "--diff-filter=A", base)
    new |= names("ls-files", "--others", "--exclude-standard")
    for path in sorted(new):
        problem = location(path)
        if problem:
            yield f"{path} {problem}"

    changed = new | names("diff", "--no-renames", "--name-only", "--diff-filter=MT", base)
    guides = names("ls-files", "--", "docs/agents", "docs/ard", "docs/engineering", "CLAUDE.md")
    for path in sorted(changed | guides):
        file = ROOT / path
        if not path.lower().endswith(".md") or file.is_symlink() or not file.is_file():
            continue
        text = file.read_text(encoding="utf-8")
        if path in changed and LOCAL.search(text):
            yield f"{path} 包含本机用户或工作树路径"
        for pointer in re.findall(r"`([^`\n]+)`", text):
            if pointer.startswith(RETIRED) and pointer not in RETIRED:
                yield f"{path} 仍指向停用路径 {pointer}"
        yield from links(path, text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="上游基线提交")
    args = parser.parse_args()
    base = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{args.base}^{{commit}}"], cwd=ROOT, text=True
    ).strip()
    problems = list(check(base))
    if problems:
        raise SystemExit("\n".join(problems))
    print("Agent 入口、文档落点与链接检查通过")
