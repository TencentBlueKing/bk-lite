"""Pi 工作区的结果读取、隔离、权限与预算。"""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.opspilot.harness.workspace import Workspace
from apps.opspilot.services.python_sandbox.result_backend import result_token_limit_for_request
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox, SandboxUnavailable
from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend


@pytest.fixture
def work():
    sandbox = PythonSandbox()
    try:
        yield Workspace(sandbox)
    finally:
        sandbox.close()


def test_preview_identifies_the_same_result_for_file_and_local_tools(work):
    content = "sample" * 500
    preview = work.offload("r-12", content, 500)
    local = re.search(r"相对路径 `([^`]+)`", preview).group(1)
    assert not Path(local).is_absolute()
    assert (Path(work.sandbox.workspace) / local).read_text() == content
    assert work.sandbox.read_workspace_file(work.result_path("r-12")).decode() == content


@pytest.mark.asyncio
async def test_result_search_and_range_read_without_execution_tools(work):
    raw = "\n".join(f"record {i}: " + ("ROOT_CAUSE" if i == 250 else "healthy") for i in range(500))
    assert {t["name"] for t in work.tools()} == {"read_file", "grep"}
    preview = work.offload("query", raw, 500)
    path = "/large_tool_results/query"
    assert path in preview and "ROOT_CAUSE" not in preview
    assert "ROOT_CAUSE" in await work.invoke("grep", {"pattern": "ROOT_CAUSE", "path": path})
    assert "ROOT_CAUSE" in await work.invoke("read_file", {"file_path": path, "offset": 240, "limit": 20})
    assert "ROOT_CAUSE" not in await work.invoke("read_file", {"file_path": path, "limit": 20})
    assert work.sandbox.read_workspace_file(path).decode() == raw
    with pytest.raises(ValueError):
        await work.invoke("execute", {"command": "echo 1"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "start, prefix, body",
    [
        ({}, "", '{"data":"' + "监控🔎" * 50000 + '","last":42}'),
        ({"offset": 1}, "首行\r\n", "第二行\r\n" + "日志" * 50000 + "\r尾行\n"),
        ({"char_offset": 0}, "", "首行\r\n下一行\n尾行\r" * 12000),
    ],
    ids=["single-json-line", "line-offset", "character-offset"],
)
async def test_read_file_continues_without_losing_characters(work, start, prefix, body):
    raw = prefix + body
    work.offload("query", raw, 1)
    path = "/large_tool_results/query"
    page = await work.invoke("read_file", {"file_path": path, **start})
    recovered = ""
    while len(body) - len(recovered) > 65536:
        assert len(page) <= 65536
        cursor = re.search(r"\n\[输出已截断，char_offset=(\d+)，remaining_chars=(\d+)\]$", page)
        assert cursor and cursor.start() > 0
        recovered += page[: cursor.start()]
        offset, remaining = map(int, cursor.groups())
        assert offset == len(prefix) + len(recovered)
        assert remaining == len(raw) - offset
        page = await work.invoke("read_file", {"file_path": path, "char_offset": offset})
    assert recovered + page == body
    assert work.sandbox.read_workspace_file(path).decode() == raw


@pytest.mark.asyncio
async def test_read_file_character_boundaries_and_existing_line_ranges(work):
    raw = "第一行\r\n第二行\n" + "a" * 65536
    work.offload("query", raw, 1)
    request = {"file_path": "/large_tool_results/query"}
    assert await work.invoke("read_file", {**request, "offset": 1, "limit": 1}) == "第二行"
    assert await work.invoke("read_file", {**request, "char_offset": len(raw) - 65536}) == "a" * 65536
    assert await work.invoke("read_file", {**request, "char_offset": len(raw)}) == ""
    with pytest.raises(ValueError):
        await work.invoke("read_file", {**request, "char_offset": -1})


@pytest.mark.asyncio
@pytest.mark.parametrize("paging", [{}, {"char_offset": 1}])
async def test_result_is_run_scoped_and_rejects_symlinks(tmp_path, work, paging):
    work.offload("query", "RESULT_SENTINEL", 1)
    path = "/large_tool_results/query"
    other = Workspace(PythonSandbox())
    try:
        with pytest.raises(ValueError):
            await other.invoke("read_file", {"file_path": path, **paging})
    finally:
        await other.close()
    secret = tmp_path / "secret.txt"
    secret.write_text("PRIVATE_SENTINEL")
    target = Path(work.sandbox.workspace) / "large_tool_results" / "query"
    target.unlink()
    target.symlink_to(secret)
    for invalid in (path, str(secret), "/large_tool_results/../../secret.txt"):
        with pytest.raises(ValueError):
            await work.invoke("read_file", {"file_path": invalid, **paging})
    assert "PRIVATE_SENTINEL" not in await work.invoke("grep", {"pattern": "PRIVATE_SENTINEL"})
    await work.close()
    with pytest.raises(SandboxUnavailable):
        await work.invoke("read_file", {"file_path": path})


@pytest.mark.asyncio
async def test_ppt_symlink_escape_is_rejected(work, tmp_path):
    work.skills = LocalSkillBackend(work.sandbox)
    target = Path(work.sandbox.workspace) / "ppt-workspace" / "link"
    target.symlink_to(tmp_path, target_is_directory=True)
    secret = tmp_path / "secret.txt"
    secret.write_text("PRIVATE_SENTINEL")
    with pytest.raises(ValueError):
        await work.invoke("write_file", {"file_path": "/ppt-workspace/link/secret.txt", "content": "changed"})
    assert secret.read_text() == "PRIVATE_SENTINEL"
    assert "PRIVATE_SENTINEL" not in await work.invoke("grep", {"pattern": "PRIVATE_SENTINEL", "path": "/ppt-workspace"})


def test_offload_preserves_media_and_reports_failed_storage(work, mocker):
    media = {"type": "image_url", "image_url": {"url": "https://example.invalid/image.png"}}
    blocks = [{"type": "text", "text": "结果\n" * 2000}, media]
    output = work.offload("mixed", blocks, 500)
    assert media in output and "/large_tool_results/mixed" in output[0]["text"]
    mocker.patch.object(work.sandbox, "write_workspace_file", side_effect=SandboxUnavailable("disk unavailable"))
    with pytest.raises(SandboxUnavailable):
        work.offload("new", blocks, 500)


@pytest.mark.parametrize("path", ["/large_tool_results/query", "large_tool_results/query", "//large_tool_results/query"])
@pytest.mark.asyncio
async def test_saved_results_cannot_be_mutated_by_file_tools(path, work):
    work.skills = LocalSkillBackend(work.sandbox)
    work.offload("query", "RESULT_SENTINEL", 1)
    with pytest.raises(ValueError):
        await work.invoke("write_file", {"file_path": path, "content": "new"})
    with pytest.raises(ValueError):
        await work.invoke("edit_file", {"file_path": path, "old_string": "RESULT", "new_string": "new"})
    assert work.sandbox.read_workspace_file("/large_tool_results/query") == b"RESULT_SENTINEL"


@pytest.mark.parametrize("single, expected", [(4000, 1000), (8000, 2000), (32000, 8000), (128000, 20000)])
def test_native_result_threshold_uses_existing_single_message_budget(single, expected):
    assert result_token_limit_for_request(SimpleNamespace(message_trim_config={"max_single_message_tokens": single})) == expected


@pytest.mark.asyncio
async def test_native_skill_output_can_be_read_without_executing_script_again(work):
    work.skills = LocalSkillBackend(work.sandbox)
    work.sandbox.write_workspace_file("/skills/demo/scripts/query.py", b"with open('runs', 'a') as f: f.write('1')\nprint('line\\n' * 1000)")
    output = await work.invoke("execute", {"command": "python /skills/demo/scripts/query.py"})
    preview = work.offload("run", output, 500)
    assert "/large_tool_results/run" in preview
    assert "line" in await work.invoke("read_file", {"file_path": "/large_tool_results/run", "offset": 500, "limit": 20})
    assert work.sandbox.read_workspace_file("runs") == b"1"


@pytest.mark.asyncio
async def test_loaded_skills_see_only_authorized_package_and_workspace(mocker):
    packages = [{"package_id": "demo", "skill_markdown": "Read the user input.", "scripts": {"answer.py": "print(6 * 7)"}}]
    mocker.patch.object(Workspace, "_resolve_skill_packages", return_value=packages)
    mocker.patch.object(Workspace, "_load_skill_package_runtime_params", return_value=({"demo": {"TOKEN": "test-secret"}}, ["test-secret"]))
    request = SimpleNamespace(extra_config={}, tools_servers=[], user_message="查询", thread_id="")
    work = await Workspace.for_request(request, {"configurable": {}})
    root = Path(work.sandbox.workspace)
    try:
        assert "/skills/demo/SKILL.md" in work.system_prompt and "test-secret" not in work.system_prompt
        assert "Read the user input." in await work.invoke("read_file", {"file_path": "/skills/demo/SKILL.md"})
        assert "42" in await work.invoke("execute", {"command": "python /skills/demo/scripts/answer.py"})
        with pytest.raises(ValueError):
            await work.invoke("execute", {"command": "cat /etc/passwd"})
    finally:
        await work.close()
    assert not root.exists()


@pytest.mark.asyncio
async def test_attachment_manifest_omits_download_credentials(mocker):
    from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY, issue_attachment_grant

    mocker.patch(
        "apps.opspilot.services.python_sandbox.attachments.resolve_attachment_grant",
        return_value=[{"id": "upload-1", "name": "table.csv", "url": "https://example.invalid/secret"}],
    )
    grant = issue_attachment_grant(owner_key="test-user", team_id="test-team")
    request = SimpleNamespace(extra_config={ATTACHMENT_GRANT_KEY: grant}, tools_servers=[], user_message="", thread_id="")
    work = await Workspace.for_request(request, {"configurable": {}})
    try:
        manifest = await work.invoke("read_file", {"file_path": "/attachments/index.json"})
        assert "upload-1" in manifest and "secret" not in manifest
        assert b"secret" in work.sandbox.read_workspace_file("/attachments/index.json")
    finally:
        await work.close()


@pytest.mark.asyncio
async def test_cancellation_skips_ppt_publication_and_cleans_directory(work, mocker):
    work._ppt_request = SimpleNamespace()
    root = Path(work.sandbox.workspace)
    publish = mocker.patch.object(work, "_publish_ppt_master_export")
    await work.close(publish=False)
    publish.assert_not_called()
    assert not root.exists()
