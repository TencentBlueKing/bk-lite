"""把一个公开 GitHub 仓库收成技能包成稿。测试用注入的 opener 代替网络。"""

from __future__ import annotations

import json
import re
import shutil
import ssl
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

import certifi

_URL_RE = re.compile(
    r"https://github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)"
    r"(?:\.git)?"
    r"(?:/(?P<kind>tree|blob)/(?P<ref>[^/\s]+)(?P<subpath>(?:/[^\s/]+)*))?"
)
_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
_VERSION_RE = re.compile(r"(?:版本|分支|tag)\s+([A-Za-z0-9_./-]+)")
_SKIP_DIRS = {"tests", "test", "__pycache__", ".git", ".github", "node_modules", "dist", "build"}
_PRIVATE_REPLY = "当前只能读取公开的 GitHub 仓库，平台没有保存可用的仓库凭证。"
_RATE_LIMIT_REPLY = "GitHub 暂时限制了继续读取公开仓库，请稍后再试。"
_NOT_REPO_REPLY = "地址不是 GitHub 仓库。"
_MISSING_REPO_REPLY = "仓库不存在。"
_MISSING_REF_REPLY = "分支或 tag 不存在。"
_DOWNLOAD_REPLY = "下载失败。"
_DOWNLOAD_INTERRUPTED = "仓库下载中断，请再试一次。"
_EMPTY_REPLY = "里面没有可用代码。"
_SHA_REPLY = "不接受 commit SHA。请指定分支名或 tag 名。"
_NO_PYTHON_REPLY = "当前只会安装 Python 依赖，这个项目不能在技能里直接跑。"
_IMPL_SUFFIXES = {".java", ".kt", ".kts", ".go", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".cs", ".rb", ".php", ".rs", ".scala", ".py", ".gradle"}
_IMPL_NAMES = {"pom.xml", "package.json", "go.mod", "build.gradle", "requirements.txt", "pyproject.toml", "README.md"}
_SKILL_SUFFIXES = {".py", ".md", ".txt", ".toml", ".json", ".yaml", ".yml"}
_FETCH_BUDGET_SECONDS = 60
_MAX_SOURCE_BYTES = 20 * 1024 * 1024
_TOO_BIG_REPLY = "仓库太大或下载太慢，请指定子目录。"


class _BudgetExceeded(Exception):
    pass


class _DownloadFailed(Exception):
    pass


class _DownloadInterrupted(Exception):
    pass


Opener = Callable[[str], tuple[int, bytes]]
# Windows 默认 OpenSSL 信任库缺 codeload.github.com 的颁发者时，urlopen 抛
# CERTIFICATE_VERIFY_FAILED。该异常被收成状态 0，最后显示成「下载失败」。
# 同一时刻 api.github.com 仍可能返回 200。certifi 的 CA 包可以完成这条链。
_GITHUB_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def find_github_url(text: str) -> str:
    match = _URL_RE.search(str(text or ""))
    return match.group(0) if match else ""


def open_github(url: str) -> tuple[int, bytes]:
    # 不走进程里的 HTTPS_PROXY。代理出口和本机不共享未登录配额，出口把每小时
    # 60 次用完时，这里仍会拿到 403，界面就显示成暂时限制。本机直连是有配额的那条。
    request = Request(url, headers={"User-Agent": "bk-lite", "Accept": "application/vnd.github+json"})
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=_GITHUB_SSL_CONTEXT))
    try:
        with opener.open(request, timeout=30) as response:
            return int(response.status), response.read()
    except HTTPError as exc:
        return int(exc.code), exc.read() or b""
    except URLError:
        return 0, b""


_DIRECT_OPEN_GITHUB = open_github


def _active_opener(opener: Opener | None) -> Opener | None:
    """测试替换 open_github。正式下载仍走带总时长的读取。"""
    if opener is not None:
        return opener
    if open_github is not _DIRECT_OPEN_GITHUB:
        return open_github
    return None


def load_public_github(
    url: str, *, user_text: str = "", version: str = "", selected: str = "", notes: str = "", opener: Opener | None = None
) -> dict[str, Any]:
    """先读目录清单，再下载这次用得到的文件。失败时只有 error，没有文件。"""
    parsed = _parse_url(url)
    if parsed is None:
        return _error("not_github", _NOT_REPO_REPLY)
    if any(_SHA_RE.match(item) for item in (version.strip(), _version_in_text(user_text), parsed["ref"]) if item):
        return _error("commit_sha", _SHA_REPLY)
    requested = _explicit_ref(parsed["ref"], user_text, version)
    fetch = _active_opener(opener)
    deadline = time.monotonic() + _FETCH_BUDGET_SECONDS
    try:
        ref, failure = _resolve_ref(parsed["owner"], parsed["repo"], requested, fetch, deadline)
        if failure:
            return failure
        status, body = _fetch_bytes(_tree_url(parsed["owner"], parsed["repo"], ref), deadline=deadline, max_bytes=_MAX_SOURCE_BYTES, opener=fetch)
    except _BudgetExceeded:
        return _error("too_large", _TOO_BIG_REPLY)
    except _DownloadInterrupted:
        return _error("download", _DOWNLOAD_INTERRUPTED)
    if status == 404:
        return _error("missing_ref", _MISSING_REF_REPLY)
    access = _access_error(status, body)
    if access:
        return access
    if status != 200 or not body:
        return _error("download", _DOWNLOAD_REPLY)
    listing, problem = _listing_from_tree(body, parsed["subpath"])
    if problem:
        return problem
    plan = _plan_download(listing, selected=selected, user_text=user_text)
    if plan.get("error"):
        return plan
    described = {"source_url": url, "source_type": "github", "version_name": ref}
    if plan.get("selection"):
        companions, skill_files = _selection_files(listing, plan["selection"])
        return {**described, "selection": plan["selection"], "companions": companions, "skill_files": skill_files}
    root = Path(tempfile.mkdtemp(prefix="github-skill-"))
    try:
        try:
            _materialize(parsed["owner"], parsed["repo"], ref, parsed["subpath"], listing, plan, root, deadline, fetch)
        except _BudgetExceeded:
            return _error("too_large", _TOO_BIG_REPLY)
        except _DownloadInterrupted:
            return _error("download", _DOWNLOAD_INTERRUPTED)
        except _DownloadFailed:
            return _error("download", _DOWNLOAD_REPLY)
        built = package_from_directory(root, user_text=user_text, selected=selected, notes=notes, repo_name=parsed["repo"])
    finally:
        shutil.rmtree(root, ignore_errors=True)
    if built.get("error"):
        return built
    built.update(described)
    return built


def download_selected_github(
    url: str,
    *,
    ref: str,
    selected: str,
    companions: list[str] | None = None,
    skill_files: dict[str, list[str]] | None = None,
    user_text: str = "",
    notes: str = "",
    opener: Opener | None = None,
) -> dict[str, Any]:
    """确认选择后只下载该入口的文件，不再读取整份目录清单。"""
    parsed = _parse_url(url)
    if parsed is None:
        return _error("not_github", _NOT_REPO_REPLY)
    branch = str(ref or "").strip()
    if not branch:
        return _error("missing_ref", _MISSING_REF_REPLY)
    chosen = list((skill_files or {}).get(selected) or [selected])
    for name in companions or []:
        if name not in chosen:
            chosen.append(name)
    listing = [(path, 0) for path in chosen]
    plan: dict[str, Any] = {"paths": chosen}
    if selected.endswith(".py"):
        plan["expand_imports"] = selected
    fetch = _active_opener(opener)
    deadline = time.monotonic() + _FETCH_BUDGET_SECONDS
    root = Path(tempfile.mkdtemp(prefix="github-skill-"))
    try:
        try:
            _materialize(parsed["owner"], parsed["repo"], branch, "", listing, plan, root, deadline, fetch)
        except _BudgetExceeded:
            return _error("too_large", _TOO_BIG_REPLY)
        except _DownloadInterrupted:
            return _error("download", _DOWNLOAD_INTERRUPTED)
        except _DownloadFailed:
            return _error("download", _DOWNLOAD_REPLY)
        built = package_from_directory(root, user_text=user_text, selected=selected, notes=notes, repo_name=parsed["repo"])
    finally:
        shutil.rmtree(root, ignore_errors=True)
    if built.get("error"):
        return built
    built.update({"source_url": url, "source_type": "github", "version_name": branch})
    return built


def _selection_files(listing: list[tuple[str, int]], selection: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    paths = [path for path, _size in listing]
    companions = [name for name in ("requirements.txt", "pyproject.toml", "README.md") if name in paths]
    skill_files = {}
    for item in selection:
        if str(item).endswith(".py"):
            continue
        files = _skill_files(paths, item)
        if files:
            skill_files[item] = files
    return companions, skill_files


def package_from_directory(root: Path, *, user_text: str = "", selected: str = "", notes: str = "", repo_name: str = "") -> dict[str, Any]:
    skills = _skill_dirs(root)
    if selected:
        chosen = _find_named(root, skills, selected)
        if chosen is not None:
            return (
                _from_skill_dir(chosen, root, notes=notes, repo_name=repo_name)
                if (chosen / "SKILL.md").is_file()
                else _from_project(root, selected=selected, notes=notes, repo_name=repo_name, user_text=user_text)
            )
        if selected in _python_entries(root):
            return _from_project(root, selected=selected, notes=notes, repo_name=repo_name, user_text=user_text)
        return _error("empty", _EMPTY_REPLY)
    if len(skills) > 1 and not (root / "SKILL.md").is_file():
        return {"selection": [path.relative_to(root).as_posix() for path in skills]}
    if len(skills) == 1:
        return _from_skill_dir(skills[0], root, notes=notes, repo_name=repo_name)
    if (root / "SKILL.md").is_file():
        return _from_skill_dir(root, root, notes=notes, repo_name=repo_name)
    return _from_project(root, selected="", notes=notes, repo_name=repo_name, user_text=user_text)


def _from_skill_dir(skill_dir: Path, root: Path, *, notes: str, repo_name: str) -> dict[str, Any]:
    markdown = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    files = _copy_tree_files(skill_dir, skill_dir)
    _add_notes(files, notes)
    name, description = _frontmatter(markdown, fallback=repo_name or skill_dir.name)
    return {
        "name": name,
        "description": description or name,
        "triggers": [name],
        "skill_markdown": markdown,
        "files": files,
        "notice": "",
        "preserve_sources": True,
    }


def _from_project(root: Path, *, selected: str, notes: str, repo_name: str, user_text: str) -> dict[str, Any]:
    entries = _python_entries(root)
    if not entries:
        files: list[dict[str, str]] = []
        readme = root / "README.md"
        if readme.is_file():
            files.append({"path": "references/README.md", "content": readme.read_text(encoding="utf-8")})
        _add_notes(files, notes)
        name = _project_name(root, repo_name)
        return {
            "name": name,
            "description": name,
            "triggers": [name],
            "skill_markdown": f"# {name}\n\n{_NO_PYTHON_REPLY}\n",
            "files": files,
            "notice": _NO_PYTHON_REPLY,
            "rewrite_source": _implementation_excerpts(root),
        }
    whole = "整个项目" in user_text or "全部能力" in user_text
    named = selected or _named_entry(user_text, entries)
    if not whole and not named and len(entries) > 1:
        return {"selection": entries}
    chosen = [named] if named and not whole else entries
    files = _manifest_files(root)
    if whole:
        files.extend(_project_sources(root))
    else:
        for entry in chosen:
            path = root / entry
            if path.is_file():
                files.append({"path": f"scripts/{path.name}", "content": path.read_text(encoding="utf-8")})
                files.extend(_local_modules(root, path))
    _add_notes(files, notes)
    files = _dedupe(files)
    name = _project_name(root, repo_name)
    commands = "\n".join(f"- {item['path']}" for item in files if item["path"].startswith("scripts/") and item["path"] != "scripts/bklite_entry.py")
    return {
        "name": name,
        "description": name,
        "triggers": [name],
        "skill_markdown": f"# {name}\n\n命令：\n{commands}\n",
        "files": files,
        "notice": "",
        "repo_title": name,
        "name_scope": "entry" if named and not whole else "repository",
        "entry_path": named if named and not whole else "",
    }


def _resolve_ref(owner: str, repo: str, requested: str, opener: Opener | None, deadline: float) -> tuple[str, dict[str, Any] | None]:
    repo_status, repo_body = _fetch_bytes(_repo_url(owner, repo), deadline=deadline, max_bytes=_MAX_SOURCE_BYTES, opener=opener)
    access = _access_error(repo_status, repo_body)
    if access:
        return "", access
    if repo_status == 404:
        return "", _error("missing_repo", _MISSING_REPO_REPLY)
    if repo_status != 200:
        return "", _error("download", _DOWNLOAD_REPLY)
    if requested:
        return requested, None
    try:
        default_branch = str(json.loads(repo_body.decode("utf-8")).get("default_branch") or "")
    except (UnicodeDecodeError, json.JSONDecodeError):
        default_branch = ""
    if not default_branch:
        return "", _error("missing_ref", _MISSING_REF_REPLY)
    return default_branch, None


def _parse_url(url: str) -> dict[str, str] | None:
    match = _URL_RE.fullmatch(str(url or "").strip())
    if not match:
        return None
    subpath = (match.group("subpath") or "").strip("/")
    return {"owner": match.group("owner"), "repo": match.group("repo"), "ref": match.group("ref") or "", "subpath": subpath}


def _version_in_text(text: str) -> str:
    match = _VERSION_RE.search(str(text or ""))
    return match.group(1) if match else ""


def _explicit_ref(url_ref: str, user_text: str, version: str) -> str:
    """只采用地址或用户原话里的分支、tag。模型自行填的 master 不算。"""
    if url_ref:
        return url_ref
    named = _version_in_text(user_text)
    if named:
        return named
    token = version.strip()
    if token and token in user_text:
        return token
    return ""


def _tree_url(owner: str, repo: str, ref: str) -> str:
    return f"https://api.github.com/repos/{quote(owner)}/{quote(repo)}/git/trees/{quote(ref, safe='/')}?recursive=1"


def _raw_url(owner: str, repo: str, ref: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{quote(owner)}/{quote(repo)}/{quote(ref, safe='/')}/{quote(path, safe='/')}"


def _fetch_bytes(url: str, *, deadline: float, max_bytes: int, opener: Opener | None) -> tuple[int, bytes]:
    if time.monotonic() >= deadline:
        raise _BudgetExceeded()
    try:
        if opener is not None:
            status, body = opener(url)
            if len(body) > max_bytes:
                raise _BudgetExceeded()
            return status, body
        return _http_get(url, deadline=deadline, max_bytes=max_bytes)
    except TimeoutError as exc:
        raise _DownloadInterrupted() from exc


def _http_get(url: str, *, deadline: float, max_bytes: int) -> tuple[int, bytes]:
    request = Request(url, headers={"User-Agent": "bk-lite", "Accept": "application/vnd.github+json"})
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=_GITHUB_SSL_CONTEXT))
    try:
        with opener.open(request, timeout=30) as response:
            return int(response.status), _read_bounded(response, deadline, max_bytes)
    except HTTPError as exc:
        try:
            return int(exc.code), _read_bounded(exc, deadline, max_bytes) or b""
        except TimeoutError as err:
            raise _DownloadInterrupted() from err
    except URLError as exc:
        if _is_read_timeout(exc):
            raise _DownloadInterrupted() from exc
        return 0, b""
    except TimeoutError as exc:
        raise _DownloadInterrupted() from exc


def _is_read_timeout(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, TimeoutError) or "timed out" in str(reason or "").lower()


def _read_bounded(response, deadline: float, max_bytes: int) -> bytes:
    chunks = []
    total = 0
    while True:
        if time.monotonic() >= deadline:
            raise _BudgetExceeded()
        chunk = response.read(65536)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > max_bytes:
            raise _BudgetExceeded()
        chunks.append(chunk)


def _listing_from_tree(body: bytes, subpath: str) -> tuple[list[tuple[str, int]], dict[str, Any] | None]:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return [], _error("download", _DOWNLOAD_REPLY)
    if not isinstance(payload, dict):
        return [], _error("download", _DOWNLOAD_REPLY)
    if payload.get("truncated"):
        return [], _error("too_large", _TOO_BIG_REPLY)
    prefix = subpath.strip("/")
    listing = []
    for item in payload.get("tree") or []:
        if not isinstance(item, dict) or item.get("type") != "blob":
            continue
        path = str(item.get("path") or "")
        if not path or path.startswith("/") or ".." in PurePosixPath(path).parts:
            continue
        if prefix:
            if not path.startswith(prefix + "/"):
                continue
            path = path[len(prefix) + 1 :]
            if not path:
                continue
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        listing.append((path, max(size, 0)))
    if prefix and not listing:
        return [], _error("empty", _EMPTY_REPLY)
    return listing, None


def _plan_download(listing: list[tuple[str, int]], *, selected: str, user_text: str) -> dict[str, Any]:
    sizes = {path: size for path, size in listing}
    paths = list(sizes)
    skills = _skill_dirs_from_paths(paths)
    wanted = selected.strip().strip("/")
    if wanted:
        if wanted in skills:
            return _sized(_skill_files(paths, wanted), sizes)
        entries = _python_entry_names(paths)
        if wanted in entries:
            planned = _sized(_entry_files(paths, wanted), sizes)
            planned["expand_imports"] = wanted
            return planned
        return _error("empty", _EMPTY_REPLY)
    if len(skills) > 1 and "" not in skills:
        return {"selection": skills}
    if len(skills) == 1:
        return _sized(_skill_files(paths, skills[0]), sizes)
    if "" in skills:
        return _sized(_skill_files(paths, ""), sizes)
    entries = _python_entry_names(paths)
    if not entries:
        return _sized(_impl_paths(paths), sizes)
    whole = "整个项目" in user_text or "全部能力" in user_text
    named = _named_entry(user_text, entries)
    if not whole and not named and len(entries) > 1:
        return {"selection": entries}
    if whole or not named:
        return _sized(_project_files(paths), sizes)
    planned = _sized(_entry_files(paths, named), sizes)
    planned["expand_imports"] = named
    return planned


def _sized(paths: list[str], sizes: dict[str, int]) -> dict[str, Any]:
    total = sum(sizes.get(path, 0) for path in paths)
    if total > _MAX_SOURCE_BYTES:
        return _error("too_large", f"源码合计 {total} 字节，超过 20 MB 上限。请指定子目录。")
    return {"paths": paths}


def _materialize(
    owner: str,
    repo: str,
    ref: str,
    subpath: str,
    listing: list[tuple[str, int]],
    plan: dict[str, Any],
    root: Path,
    deadline: float,
    opener: Opener | None,
) -> None:
    sizes = {path: size for path, size in listing}
    prefix = subpath.strip("/")
    downloaded = 0
    written = []
    for path in plan.get("paths") or []:
        downloaded += _write_blob(owner, repo, ref, path, _remote_path(prefix, path), sizes.get(path, 0), root, deadline, opener, downloaded)
        written.append(path)
    entry = str(plan.get("expand_imports") or "")
    if not entry:
        return
    queue = [entry]
    seen = set(written)
    while queue and len(written) < 30:
        current = queue.pop(0)
        try:
            text = (root / current).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        parent = PurePosixPath(current).parent
        for imported in re.findall(r"^(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", text, flags=re.M):
            if imported in sys.stdlib_module_names:
                continue
            sibling = f"{imported}.py" if parent.as_posix() == "." else f"{parent.as_posix()}/{imported}.py"
            if sibling in seen:
                continue
            seen.add(sibling)
            try:
                downloaded += _write_blob(
                    owner,
                    repo,
                    ref,
                    sibling,
                    _remote_path(prefix, sibling),
                    sizes.get(sibling, 0),
                    root,
                    deadline,
                    opener,
                    downloaded,
                )
            except _DownloadFailed:
                if sibling in sizes:
                    raise
                continue
            written.append(sibling)
            queue.append(sibling)


def _remote_path(prefix: str, path: str) -> str:
    return f"{prefix}/{path}" if prefix else path


def _write_blob(
    owner: str, repo: str, ref: str, path: str, remote: str, declared: int, root: Path, deadline: float, opener: Opener | None, downloaded: int
) -> int:
    if downloaded + declared > _MAX_SOURCE_BYTES:
        raise _BudgetExceeded()
    status, body = _fetch_bytes(
        _raw_url(owner, repo, ref, remote),
        deadline=deadline,
        max_bytes=_MAX_SOURCE_BYTES - downloaded,
        opener=opener,
    )
    if status != 200:
        raise _DownloadFailed()
    if downloaded + len(body) > _MAX_SOURCE_BYTES:
        raise _BudgetExceeded()
    target = root / path
    if root.resolve() not in target.resolve().parents:
        raise _DownloadFailed()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    return len(body)


def _skill_dirs_from_paths(paths: list[str]) -> list[str]:
    found = []
    for path in sorted(paths):
        if _skipped(path) or PurePosixPath(path).name != "SKILL.md":
            continue
        parent = PurePosixPath(path).parent.as_posix()
        parent = "" if parent == "." else parent
        if parent not in found:
            found.append(parent)
    return found


def _python_entry_names(paths: list[str]) -> list[str]:
    entries = []
    for path in sorted(paths):
        pure = PurePosixPath(path)
        if pure.suffix != ".py" or pure.name in {"setup.py", "conftest.py"} or _skipped(path):
            continue
        entries.append(path)
    return entries


def _skill_files(paths: list[str], skill_dir: str) -> list[str]:
    prefix = f"{skill_dir}/" if skill_dir else ""
    chosen = []
    for path in paths:
        if skill_dir and path != skill_dir and not path.startswith(prefix):
            continue
        relative = path[len(prefix) :] if prefix else path
        if not relative or _skipped(relative):
            continue
        if PurePosixPath(relative).name == "SKILL.md" or PurePosixPath(relative).suffix.lower() in _SKILL_SUFFIXES:
            chosen.append(path)
    return chosen


def _impl_paths(paths: list[str]) -> list[str]:
    chosen = []
    for path in paths:
        if _skipped(path):
            continue
        pure = PurePosixPath(path)
        if pure.name in _IMPL_NAMES or pure.suffix.lower() in _IMPL_SUFFIXES:
            chosen.append(path)
    return chosen


def _entry_files(paths: list[str], entry: str) -> list[str]:
    chosen = [entry]
    for name in ("requirements.txt", "pyproject.toml", "README.md"):
        if name in paths:
            chosen.append(name)
    return chosen


def _project_files(paths: list[str]) -> list[str]:
    entries = set(_python_entry_names(paths))
    chosen = []
    for path in paths:
        if path in entries or path in {"requirements.txt", "pyproject.toml", "README.md"}:
            chosen.append(path)
    return chosen


def _skipped(path: str) -> bool:
    return any(part in _SKIP_DIRS or part.startswith(".") or part == ".env" or part.startswith(".env") for part in PurePosixPath(path).parts)


def _repo_url(owner: str, repo: str) -> str:
    return f"https://api.github.com/repos/{owner}/{repo}"


def _is_rate_limited(status: int, body: bytes) -> bool:
    """GitHub 对公开仓库的访问次数限制也返回 403 或 429。"""
    if status not in {403, 429}:
        return False
    return b"rate limit" in body.lower()


def _access_error(status: int, body: bytes) -> dict[str, Any] | None:
    if _is_rate_limited(status, body):
        return _error("rate_limit", _RATE_LIMIT_REPLY)
    if status in {401, 403} or _is_private(status, body):
        return _error("private", _PRIVATE_REPLY)
    return None


def _is_private(status: int, body: bytes) -> bool:
    if status == 404:
        return False
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return bool(isinstance(payload, dict) and payload.get("private"))


def _skill_dirs(root: Path) -> list[Path]:
    found = []
    if (root / "SKILL.md").is_file():
        found.append(root)
    for path in sorted(root.rglob("SKILL.md")):
        if any(part in _SKIP_DIRS or part.startswith(".") for part in path.relative_to(root).parts):
            continue
        if path.parent not in found:
            found.append(path.parent)
    return found


def _find_named(root: Path, skills: list[Path], selected: str) -> Path | None:
    wanted = selected.strip().strip("/")
    for skill in skills:
        if skill.relative_to(root).as_posix() in {"", ".", wanted} or skill.name == wanted:
            return skill
    candidate = root / wanted
    return candidate if candidate.is_dir() else None


def _implementation_excerpts(root: Path) -> str:
    """把 README 和实现文件的全文交给模型，供它改写成 Python。不设字符上限。"""
    chosen = []
    readme = root / "README.md"
    if readme.is_file():
        chosen.append(readme)
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path in chosen:
            continue
        relative = path.relative_to(root)
        if any(part in _SKIP_DIRS or part.startswith(".") for part in relative.parts):
            continue
        if path.name not in _IMPL_NAMES and path.suffix.lower() not in _IMPL_SUFFIXES:
            continue
        chosen.append(path)

    def _rank(path: Path) -> tuple[int, str]:
        rel = path.relative_to(root).as_posix()
        if rel == "README.md":
            return (0, rel)
        if rel.startswith("src/"):
            return (1, rel)
        return (2, rel)

    chunks = []
    for path in sorted(chosen, key=_rank):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        chunks.append(f"### {path.relative_to(root).as_posix()}\n{text}")
    return "\n\n".join(chunks)


def _python_entries(root: Path) -> list[str]:
    entries = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        parts = PurePosixPath(relative).parts
        if any(part in _SKIP_DIRS or part.startswith(".") for part in parts):
            continue
        if path.name in {"setup.py", "conftest.py"}:
            continue
        entries.append(relative)
    return entries


def _named_entry(user_text: str, entries: list[str]) -> str:
    for entry in entries:
        if Path(entry).name in user_text or entry in user_text:
            return entry
    return ""


def _manifest_files(root: Path) -> list[dict[str, str]]:
    files = []
    for name in ("requirements.txt", "pyproject.toml"):
        path = root / name
        if path.is_file():
            files.append({"path": name, "content": path.read_text(encoding="utf-8")})
    return files


def _local_modules(root: Path, entry: Path) -> list[dict[str, str]]:
    text = entry.read_text(encoding="utf-8")
    files = []
    for imported in re.findall(r"^(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", text, flags=re.M):
        module = entry.parent / f"{imported}.py"
        if module.is_file() and module != entry:
            files.append({"path": f"scripts/{module.name}", "content": module.read_text(encoding="utf-8")})
    return files


def _project_sources(root: Path) -> list[dict[str, str]]:
    files = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        if any(part in _SKIP_DIRS or part.startswith(".") for part in relative.parts):
            continue
        if path.name in {"setup.py", "conftest.py"}:
            continue
        files.append({"path": f"scripts/{relative.as_posix()}", "content": path.read_text(encoding="utf-8")})
    return files


def _copy_tree_files(skill_dir: Path, root: Path) -> list[dict[str, str]]:
    files = []
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file() or path.name == "SKILL.md":
            continue
        relative = path.relative_to(skill_dir).as_posix()
        if any(part in _SKIP_DIRS or part.startswith(".") or part == ".env" or part.startswith(".env") for part in PurePosixPath(relative).parts):
            continue
        if path.suffix.lower() not in {".py", ".md", ".txt", ".toml", ".json", ".yaml", ".yml"}:
            continue
        target = relative
        if path.suffix == ".py":
            target = f"scripts/{relative.removeprefix('scripts/')}"
        elif path.name not in {"requirements.txt", "pyproject.toml"}:
            target = f"references/{relative}"
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        files.append({"path": target, "content": content})
    return files


def _add_notes(files: list[dict[str, str]], notes: str) -> None:
    text = str(notes or "").strip()
    if text:
        files.append({"path": "references/from-conversation.md", "content": text})


def _dedupe(files: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = set()
    result = []
    for item in files:
        if item["path"] in seen:
            continue
        seen.add(item["path"])
        result.append(item)
    return result


def _readme_title(text: str) -> str:
    for line in str(text or "").splitlines():
        match = _HEADING_RE.match(line.strip())
        if not match:
            continue
        title = " ".join(match.group(1).split())
        if title:
            return title[:255]
    return ""


def _project_name(root: Path, repo_name: str) -> str:
    title = ""
    readme = root / "README.md"
    if readme.is_file():
        try:
            title = _readme_title(readme.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            title = ""
    return (title or repo_name or root.name or "skill")[:255]


def _frontmatter(markdown: str, *, fallback: str) -> tuple[str, str]:
    name = fallback
    description = fallback
    if markdown.startswith("---"):
        end = markdown.find("\n---", 3)
        block = markdown[3:end] if end != -1 else ""
        for line in block.splitlines():
            if line.startswith("name:"):
                name = line.split(":", 1)[1].strip().strip("\"'") or name
            if line.startswith("description:"):
                description = line.split(":", 1)[1].strip().strip("\"'") or description
    return name[:255], description


def _error(code: str, message: str) -> dict[str, Any]:
    return {"error": message, "code": code}
