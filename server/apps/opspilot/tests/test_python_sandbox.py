from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain_core.messages import ToolMessage

from apps.opspilot.metis.llm.middleware.python_sandbox import PythonSandboxMiddleware
from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct
from apps.opspilot.metis.llm.tools.shell.shell_tools import shell_execute
from apps.opspilot.services.python_sandbox.result_backend import build_result_backend
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox


@pytest.mark.parametrize("content", ["existing policy", [{"type": "text", "text": "existing policy", "cache_control": {"type": "ephemeral"}}], None])
@pytest.mark.parametrize("async_call", [False, True])
@pytest.mark.asyncio
async def test_execution_guidance_preserves_system_message_without_starting_workspace(content, async_call):
    from langchain.agents.middleware import ModelRequest
    from langchain_core.messages import AIMessage, SystemMessage

    system = SystemMessage(content=content, id="policy") if content is not None else None
    request = ModelRequest(model=SimpleNamespace(), messages=[], system_message=system, tools=[], state={}, runtime=SimpleNamespace())
    sandbox = PythonSandbox()
    middleware = PythonSandboxMiddleware(sandbox)
    answer = AIMessage(content="done")

    def handler(prepared):
        assert "ijson" in prepared.system_message.text
        assert "PIP_TARGET" in prepared.system_message.text
        assert "/skills/" in prepared.system_message.text
        assert "ppt-workspace" not in prepared.system_message.text
        assert "盘符" in prepared.system_message.text
        assert "{workspace}" not in prepared.system_message.text
        assert "OPSPILOT_WORKSPACE" in prepared.system_message.text
        assert sandbox.workspace.casefold() not in prepared.system_message.text.casefold()
        assert "不是容器" in prepared.system_message.text
        assert "目标主机或容器节点的操作只走授权作业工具" in prepared.system_message.text
        assert "large_tool_results/<文件名>" in prepared.system_message.text
        if system is not None:
            assert prepared.system_message.id == "policy"
            assert "existing policy" in prepared.system_message.text
            if isinstance(content, list):
                assert prepared.system_message.content[0] == content[0]
        return answer

    async def async_handler(prepared):
        return handler(prepared)

    result = await middleware.awrap_model_call(request, async_handler) if async_call else middleware.wrap_model_call(request, handler)
    assert result is answer
    assert request.system_message is system
    if system is not None:
        assert system.content == content
    sandbox.close()


def test_python_tool_uses_run_sandbox_and_fails_closed():
    sandbox = MagicMock()
    sandbox.execute.return_value = "42"
    assert python_execute_direct.invoke({"code": "6 * 7"}, config={"configurable": {"python_sandbox": sandbox}}) == "42"
    sandbox.execute.assert_called_once_with("6 * 7")
    assert "执行环境不可用" in python_execute_direct.invoke({"code": "import os"}, config={"configurable": {}})


def test_real_middleware_to_local_execution_tools():
    sandbox = PythonSandbox()
    try:
        payload = "[" + ",".join('{"value": 2}' for _ in range(1000)) + "]"
        middleware = FilesystemMiddleware(backend=build_result_backend(sandbox), tool_token_limit_before_evict=1000)
        request = SimpleNamespace(tool_call={"name": "alerts_list_alerts"}, runtime=None)
        tool_message = ToolMessage(content=payload, tool_call_id="call-chain")
        output = middleware.wrap_tool_call(request, lambda _: tool_message)
        assert "/large_tool_results/call-chain" in output.content
        assert len(output.content) < len(payload)
        config = {"configurable": {"python_sandbox": sandbox}}
        path = "large_tool_results/call-chain"
        code = f'import json\nwith open({path!r}) as f: rows = json.load(f)\nsum(row["value"] for row in rows)'
        assert python_execute_direct.invoke({"code": code}, config=config) == "2000"
        assert int(shell_execute.invoke({"commands": [f"wc -c < {path}"]}, config=config)) == len(payload.encode("utf-8"))
    finally:
        sandbox.close()


def test_agent_middlewares_pass_file_path_and_sandbox_to_python():
    import re

    from deepagents.middleware.filesystem import FilesystemMiddleware
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langchain_core.tools import tool

    @tool
    def alerts_list_alerts() -> str:
        """Return alerts."""
        return "[" + ",".join('{"value": 2}' for _ in range(1000)) + "]"

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            tool_messages = [m for m in messages if isinstance(m, ToolMessage)]
            if not tool_messages:
                msg = AIMessage(content="", tool_calls=[{"name": "alerts_list_alerts", "args": {}, "id": "alerts"}])
            elif len(tool_messages) == 1:
                match = re.search(r"/large_tool_results/alerts", tool_messages[0].content)
                assert match is not None
                code = f'import json\nwith open({(sandbox.workspace + match.group())!r}) as f: rows=json.load(f)\nsum(r["value"] for r in rows)'
                msg = AIMessage(content="", tool_calls=[{"name": "python_execute_direct", "args": {"code": code}, "id": "python"}])
            else:
                msg = AIMessage(content=tool_messages[-1].content)
            return ChatResult(generations=[ChatGeneration(message=msg)])

    sandbox = PythonSandbox()
    try:
        agent = create_agent(
            model=Model(responses=[]),
            tools=[alerts_list_alerts, python_execute_direct],
            middleware=[
                FilesystemMiddleware(backend=build_result_backend(sandbox), tool_token_limit_before_evict=1000),
                PythonSandboxMiddleware(sandbox),
            ],
        )
        result = agent.invoke({"messages": [HumanMessage(content="统计告警")]}, config={"configurable": {"python_sandbox": sandbox}})
        assert result["messages"][-1].content == "2000"
    finally:
        sandbox.close()


def test_attachment_tool_publishes_sandbox_bytes(mocker):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    sandbox = MagicMock()
    sandbox.read_workspace_file.return_value = b"%PDF-document"
    asset = SimpleNamespace(attachment_id="a", filename="report.pdf", mime_type="application/pdf", id=5)
    mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
    create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
    mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
    result = module.generate_attachment_file.invoke(
        {"filename": "report.pdf", "file_type": "pdf", "sandbox_path": "/workspace/report.pdf"},
        config={"configurable": {"execution_id": "run", "python_sandbox": sandbox}},
    )
    assert result["file_url"] == "/download"
    assert create.call_args.kwargs["content_bytes"] == b"%PDF-document"
    sandbox.read_workspace_file.assert_called_once_with("/workspace/report.pdf")


def test_attachment_tool_publishes_gif_bytes(mocker):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    sandbox = MagicMock()
    sandbox.read_workspace_file.return_value = b"GIF89a"
    asset = SimpleNamespace(attachment_id="a", filename="roll.gif", mime_type="image/gif", id=6)
    mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
    create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
    mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
    result = module.generate_attachment_file.invoke(
        {"filename": "roll.gif", "file_type": "gif", "sandbox_path": "/skills/slack/scripts/roll.gif"},
        config={"configurable": {"execution_id": "run", "python_sandbox": sandbox}},
    )
    assert result["file_url"] == "/download"
    assert create.call_args.kwargs["content_bytes"] == b"GIF89a"
    assert create.call_args.kwargs["mime_type"] == "image/gif"


def test_attachment_tool_rejects_gif_text_content(mocker):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
    with pytest.raises(ValueError, match="sandbox_path"):
        module.generate_attachment_file.invoke(
            {"filename": "roll.gif", "file_type": "gif", "content": "not-bytes"},
            config={"configurable": {"execution_id": "run"}},
        )


def test_attachment_tool_rejects_mismatched_sandbox_file(mocker):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    sandbox = MagicMock()
    mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
    with pytest.raises(ValueError, match="扩展名"):
        module.generate_attachment_file.invoke(
            {"filename": "report.pdf", "file_type": "pdf", "sandbox_path": "/workspace/report.txt"},
            config={"configurable": {"execution_id": "run", "python_sandbox": sandbox}},
        )
    sandbox.read_workspace_file.assert_not_called()


def test_real_sandbox_to_attachment_preserves_binary(mocker):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    sandbox = PythonSandbox()
    try:
        payload = bytes(range(256)) * 500
        sandbox.write_workspace_file(sandbox.workspace + "/report.pdf", payload)
        asset = SimpleNamespace(attachment_id="a", filename="report.pdf", mime_type="application/pdf", id=5)
        mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
        create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
        mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
        result = module.generate_attachment_file.invoke(
            {"filename": "report.pdf", "file_type": "pdf", "sandbox_path": sandbox.workspace + "/report.pdf"},
            config={"configurable": {"execution_id": "run", "python_sandbox": sandbox}},
        )
        assert result["file_url"] == "/download"
        assert create.call_args.kwargs["content_bytes"] == payload
    finally:
        sandbox.close()


def test_attachment_tool_reads_virtual_skill_gif(mocker):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    sandbox = PythonSandbox()
    try:
        sandbox.write_workspace_file(sandbox.workspace + "/skills/pkg/roll.gif", b"GIF89a")
        asset = SimpleNamespace(attachment_id="a", filename="roll.gif", mime_type="image/gif", id=7)
        mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
        create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
        mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
        result = module.generate_attachment_file.invoke(
            {"filename": "roll.gif", "file_type": "gif", "sandbox_path": "/skills/pkg/roll.gif"},
            config={"configurable": {"execution_id": "run", "python_sandbox": sandbox}},
        )
        assert result["file_url"] == "/download"
        assert create.call_args.kwargs["content_bytes"] == b"GIF89a"
        with pytest.raises(ValueError, match="工作目录"):
            sandbox.read_workspace_file("/skills/../outside.gif")
    finally:
        sandbox.close()


def test_deepagents_skill_backend_shares_workspace_files():
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    sandbox = PythonSandbox()
    backend = LocalSkillBackend(sandbox)
    try:
        assert build_result_backend(sandbox).write("/large_tool_results/number", "41").error is None
        path = sandbox.files()[0].replace("\\", "/")
        result = backend.execute(f'python -c "print(int(open({path!r}).read())+1)"')
        assert result.exit_code == 0
        assert result.output == "42"
        written = backend.write(sandbox.workspace + "/skills/demo/SKILL.md", "skill content")
        assert not written.error
        assert "skill content" in sandbox.execute("open('skills/demo/SKILL.md').read()")
        assert backend.read(sandbox.workspace + "/skills/demo/SKILL.md").file_data["content"] == "skill content"
    finally:
        sandbox.close()


def test_skill_listing_and_read_use_virtual_paths():
    from pathlib import Path

    from deepagents.backends.utils import validate_path

    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    sandbox = PythonSandbox()
    backend = LocalSkillBackend(sandbox)
    try:
        host = str(Path(sandbox.workspace) / "skills" / "demo" / "SKILL.md")
        written = backend.write(host, "draw")
        assert written.error is None
        assert written.path == "/skills/demo/SKILL.md"
        listed = backend.ls(str(Path(sandbox.workspace) / "skills"))
        assert listed.error is None
        shown = "\n".join(item["path"] for item in listed.entries)
        assert "/skills/demo" in shown.replace("\\", "/")
        assert sandbox.workspace.casefold() not in shown.casefold()
        assert backend.read("/skills/demo/SKILL.md").file_data["content"] == "draw"

        class Request:
            def __init__(self, tool_call):
                self.tool_call = tool_call

            def override(self, *, tool_call):
                return Request(tool_call)

        seen = {}

        def handler(request):
            seen["path"] = request.tool_call["args"]["file_path"]
            return backend.read(validate_path(seen["path"])).file_data["content"]

        result = PythonSandboxMiddleware(sandbox).wrap_tool_call(
            Request({"name": "read_file", "args": {"file_path": host}, "id": "read"}),
            handler,
        )
        assert seen["path"] == "/skills/demo/SKILL.md"
        assert result == "draw"
        assert backend.read("/skills/../outside.txt").error == "只能访问本轮任务目录"
        printed = backend.execute("python -c \"import pathlib; print(pathlib.Path('skills/demo/SKILL.md').resolve())\"")
        assert printed.exit_code == 0
        assert "/skills/demo/SKILL.md" in printed.output.replace("\\", "/")
        assert sandbox.workspace.casefold() not in printed.output.casefold()
    finally:
        sandbox.close()


def test_host_skill_path_and_virtual_path_are_the_same_file():
    sandbox = PythonSandbox()
    try:
        host = sandbox.workspace + "/skills/pkg/roll.gif"
        sandbox.write_workspace_file(host, b"GIF89a")
        assert sandbox.read_workspace_file("/skills/pkg/roll.gif") == b"GIF89a"
        assert sandbox._file_path(host).resolve() == sandbox._file_path("/skills/pkg/roll.gif").resolve()
        assert sandbox._file_path(host).read_bytes() == b"GIF89a"
    finally:
        sandbox.close()


def test_attachment_turn_prompt_does_not_leak_workspace():
    from pathlib import Path

    from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_README

    sandbox = PythonSandbox(attachments=[{"id": "upload-1", "name": "notes.txt", "size": 4, "url": "http://127.0.0.1/notes"}])
    try:
        turn_prompt = "你是助手。\n" + ATTACHMENT_README
        assert "{workspace}" not in turn_prompt
        assert sandbox.workspace.casefold() not in turn_prompt.casefold()
        assert "/attachments/index.json" in turn_prompt
        assert "python attachments/read.py" in turn_prompt
        assert (Path(sandbox.workspace) / "attachments" / "index.json").is_file()
    finally:
        sandbox.close()


def test_skill_environment_is_scoped_and_output_is_redacted():
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    sandbox = PythonSandbox()
    backend = LocalSkillBackend(sandbox, params_by_package={"demo": {"API_KEY": "secret-sentinel"}}, secret_values=["secret-sentinel"])
    try:
        result = backend.execute("echo /skills/demo/test $API_KEY")
        assert result.exit_code == 0
        assert "secret-sentinel" not in result.output
        assert "***" in result.output
        result = backend.execute("echo ${API_KEY:-missing}")
        assert result.output == "missing"
    finally:
        sandbox.close()


def test_skill_command_supports_existing_virtual_skill_paths():
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    sandbox = PythonSandbox()
    backend = LocalSkillBackend(sandbox)
    try:
        sandbox.write_workspace_file(sandbox.workspace + "/skills/demo/script.py", b'print("skill-ok")')
        result = backend.execute("python /skills/demo/script.py")
        assert result.exit_code == 0
        assert result.output == "skill-ok"
    finally:
        sandbox.close()


def test_skill_command_rewrites_windows_users_workspace_without_re_escape(mocker):
    """C:\\Users\\... 不得再触发 bad escape \\U，且交给 sh 的路径要用正斜杠。"""
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    sandbox = mocker.Mock()
    sandbox.workspace = r"C:\Users\kido\AppData\Local\Temp\opspilot-run-test"
    sandbox.execute_command.return_value = SimpleNamespace(output="ok", exit_code=0)
    backend = LocalSkillBackend(sandbox)
    result = backend.execute("python /skills/ppt-master/scripts/svg_to_pptx.py projects/demo --quick-generate")
    assert result.exit_code == 0
    command = sandbox.execute_command.call_args.args[0]
    assert command.startswith("python C:/Users/kido/AppData/Local/Temp/opspilot-run-test/skills/ppt-master/")
    assert r"\Users" not in command
    assert " /skills/" not in command


def test_ppt_execute_rejects_probe_and_export_before_pages_exist():
    from pathlib import Path

    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    sandbox = PythonSandbox()
    try:
        backend = LocalSkillBackend(sandbox, ppt_workspace=sandbox.workspace + "/ppt-workspace")
        listed = backend.execute("ls -la /ppt-workspace/projects/alarm-summary_20261123/svg_output")
        assert listed.exit_code == 126
        assert "不要探测目录" in listed.output
        exported = backend.execute("python /skills/ppt-master/scripts/svg_to_pptx.py projects/alarm-summary_20261123 --quick-generate")
        assert exported.exit_code == 126
        assert "write_file" in exported.output
        touched = backend.execute("mkdir -p projects && touch projects/from-cwd.txt")
        assert touched.exit_code == 0, touched.output
        assert (Path(sandbox.workspace) / "ppt-workspace" / "projects" / "from-cwd.txt").is_file()
        sandbox.write_workspace_file(sandbox.workspace + "/ppt-workspace/projects/demo/svg_output/01.svg", b"<svg/>")
        ready = backend.execute("python /skills/ppt-master/scripts/svg_to_pptx.py projects/demo --quick-generate")
        assert ready.exit_code != 126
    finally:
        sandbox.close()


def test_ppt_write_file_is_not_rejected_as_python_inline():
    from pathlib import Path

    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    sandbox = PythonSandbox()
    try:
        backend = LocalSkillBackend(sandbox, ppt_workspace=sandbox.workspace + "/ppt-workspace")
        probed = backend.execute('python -c "print(1)"')
        assert probed.exit_code == 126
        assert "不要 python -c" in probed.output
        written = backend.write("/ppt-workspace/projects/demo/svg_output/01.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>")
        assert written.error is None, written.error
        page = Path(sandbox.workspace) / "ppt-workspace" / "projects" / "demo" / "svg_output" / "01.svg"
        assert page.read_text(encoding="utf-8").startswith("<svg")
    finally:
        sandbox.close()


def test_formal_skill_builder_uses_same_workspace_as_python(mocker, tmp_path):
    from apps.opspilot.metis.llm.chain.skill_sandbox import SkillSandboxMixin
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    node = SkillSandboxMixin()
    mocker.patch.object(node, "_load_skill_package_runtime_params", return_value=({}, []))
    host_shell = mocker.patch("deepagents.backends.LocalShellBackend", side_effect=AssertionError("host execution"))
    sandbox = PythonSandbox()
    package = {
        "name": "demo",
        "scripts": {"change.py": 'from pathlib import Path\np=Path("value.txt")\np.write_text(str(int(p.read_text())+1))'},
    }
    try:
        backend, sources, directory = node._build_skill_backend_and_sources(SimpleNamespace(extra_config={}), packages=[package], sandbox=sandbox)
        assert isinstance(backend, LocalSkillBackend)
        assert sources == ["/skills/"] and directory is None
        assert sandbox.execute('open("value.txt", "w").write("41")') == "2"
        result = backend.execute("python /skills/demo/scripts/change.py")
        assert result.exit_code == 0
        assert sandbox.read_workspace_file(sandbox.workspace + "/value.txt") == b"42"
        host_shell.assert_not_called()
    finally:
        sandbox.close()


def test_attachment_grant_rejects_tampering_before_query(mocker):
    from django.core import signing

    from apps.opspilot.services.python_sandbox.attachments import issue_attachment_grant, resolve_attachment_grant

    query = mocker.patch("apps.opspilot.models.ChatAttachment.objects.filter")
    token = issue_attachment_grant(owner_key="alice", team_id="a")
    with pytest.raises(signing.BadSignature):
        resolve_attachment_grant(token + "tampered")
    query.assert_not_called()


def test_attachment_grant_rechecks_owner_team_and_conversation(mocker):
    from apps.opspilot.services.python_sandbox.attachments import issue_attachment_grant, resolve_attachment_grant

    upload = SimpleNamespace(id=42, owner_key="alice", team_id="a")
    token = issue_attachment_grant(owner_key="alice", team_id="a", attachments=[upload])
    query = mocker.patch("apps.opspilot.models.ChatAttachment.objects.filter", return_value=[])
    mocker.patch("apps.opspilot.models.WorkflowAttachmentAsset.objects.filter", return_value=[])
    assert resolve_attachment_grant(token) == []
    assert query.call_args.kwargs == {"pk__in": [42], "owner_key": "alice", "team_id": "a", "status": "ready"}


def test_attachment_grant_expiration(mocker):
    from django.core import signing

    from apps.opspilot.services.python_sandbox.attachments import issue_attachment_grant, resolve_attachment_grant

    mocker.patch("django.core.signing.time.time", return_value=1000)
    token = issue_attachment_grant(owner_key="alice", team_id="a")
    mocker.patch("django.core.signing.time.time", return_value=5000)
    with pytest.raises(signing.SignatureExpired):
        resolve_attachment_grant(token)


def test_skill_and_attachment_plan_exposes_execute():
    from apps.opspilot.metis.llm.chain.deepagent_assembly import DeepAgentAssemblyMixin

    visible, hidden = DeepAgentAssemblyMixin._build_planned_execution_tool_visibility(
        skill_sources=["/workspace/skills/"],
        skills_only_plan=False,
        registered_tools=[],
    )
    assert "execute" in visible and "execute" not in hidden


@pytest.mark.asyncio
async def test_run_workspace_cleanup_on_setup_failure_preserves_exception(mocker, caplog):
    import logging

    from apps.opspilot.metis.llm.chain.node import ToolsNodes

    nodes = {}
    graph = SimpleNamespace(add_node=lambda name, fn: nodes.update({name: fn}))
    node = ToolsNodes()
    name = await node.build_deepagent_nodes(graph, composite_node_name="sandbox-test")
    sandbox = mocker.MagicMock()
    sandbox.close.side_effect = RuntimeError("secret-cleanup-sentinel")
    mocker.patch("apps.opspilot.services.python_sandbox.runtime.PythonSandbox", return_value=sandbox)
    error = RuntimeError("original-setup-error")
    mocker.patch.object(node, "get_llm_client", side_effect=error)
    request = SimpleNamespace(extra_config={}, system_message_prompt="", thread_id="cleanup-test")
    caplog.set_level(logging.WARNING, logger="opspilot")
    with pytest.raises(RuntimeError) as caught:
        await nodes[name]({"messages": []}, {"configurable": {"graph_request": request}})
    assert caught.value is error
    sandbox.close.assert_called_once()
    records = [r for r in caplog.records if "python_sandbox_cleanup_failed" in r.msg]
    assert len(records) == 1
    record = records[0]
    assert record.msg == "event=python_sandbox_cleanup_failed execution_id=%s failed_stage=cleanup error_type=%s"
    assert record.args == ("cleanup-test", "RuntimeError")
    assert record.getMessage().endswith("execution_id=cleanup-test failed_stage=cleanup error_type=RuntimeError")
    assert not record.exc_info
    assert "secret-cleanup-sentinel" not in logging.Formatter().format(record)


def test_sync_ppt_workspace_copies_a_slide(tmp_path):
    from pathlib import Path

    from apps.opspilot.services.python_sandbox.ppt import sync_ppt_workspace

    sandbox = PythonSandbox()
    try:
        slide = Path(sandbox.workspace) / "ppt-workspace" / "projects" / "demo" / "svg_output"
        slide.mkdir(parents=True)
        (slide / "01.svg").write_text("<svg>ok</svg>", encoding="utf-8")
        sync_ppt_workspace(sandbox, tmp_path)
    finally:
        sandbox.close()

    copied = tmp_path / "projects" / "demo" / "svg_output" / "01.svg"
    assert copied.read_text(encoding="utf-8") == "<svg>ok</svg>"


def test_ppt_master_materializes_and_exports_in_local_workspace(mocker, tmp_path, monkeypatch):
    import io
    import zipfile
    from pathlib import Path

    from apps.opspilot.metis.llm.chain.skill_sandbox import SkillSandboxMixin
    from apps.opspilot.services.ppt_master_runtime import discard_ppt_run, inspect_ppt_run, materialize_ppt_export, newest_export_pptx

    monkeypatch.setenv("OPSPILOT_PPT_TMP_ROOT", str(tmp_path))
    package_root = Path(__file__).resolve().parents[1] / "support-files" / "skill_packages" / "ppt-master"
    package = {"package_id": "ppt-master", "name": "ppt-master", "extracted_root": package_root}
    request = SimpleNamespace(extra_config={}, thread_id="ppt-workspace-test")
    node = SkillSandboxMixin()
    mocker.patch.object(node, "_load_skill_package_runtime_params", return_value=({}, []))
    sandbox = PythonSandbox()
    try:
        backend, _, directory = node._build_skill_backend_and_sources(request, packages=[package], sandbox=sandbox)
        for number in range(1, 4):
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720">'
                '<rect width="1280" height="720" fill="#fff"/>'
                f'<text x="80" y="150" font-size="42" font-family="Microsoft YaHei">本地验证 {number}</text></svg>'
            )
            assert not backend.write(f"/ppt-workspace/projects/demo/svg_output/slide_{number:02}.svg", svg).error
        assert inspect_ppt_run(Path(directory), sandbox=sandbox) == (False, 3)
        host_exec = mocker.patch("apps.opspilot.services.ppt_master_runtime.subprocess.run", side_effect=AssertionError("host exporter used"))
        execution = mocker.spy(sandbox, "execute_command")
        assert materialize_ppt_export(sandbox, Path(directory)) == "exported", execution.spy_return.output
        host_exec.assert_not_called()
        data = newest_export_pptx(Path(directory)).read_bytes()
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            slides = [name for name in archive.namelist() if name.startswith("ppt/slides/slide") and name.endswith(".xml")]
            assert len(slides) == 3
    finally:
        sandbox.close()
        discard_ppt_run(request)


def test_html_report_placeholder_can_be_retried_with_finished_tables(mocker):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    asset = SimpleNamespace(attachment_id="a", filename="report.html", mime_type="text/html", id=5)
    create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
    mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
    config = {"configurable": {"execution_id": "run", "attachment_run_token": "html-report-retry"}}
    args = {"filename": "report.html", "file_type": "html"}
    with pytest.raises(ValueError, match="占位"):
        module.generate_attachment_file.invoke({**args, "content": "<html><head><title>汇总</title></head><body>占位，随后由脚本渲染覆盖</body></html>"}, config)
    create.assert_not_called()
    result = module.generate_attachment_file.invoke(
        {**args, "content_format": "markdown", "content": "## 对象分布\n\n| 对象 | 数量 |\n| --- | --- |\n| order-db | 427 |"}, config
    )
    assert result["file_url"] == "/download"
    body = create.call_args.kwargs["content_bytes"].decode()
    assert "<table" in body and "order-db" in body and "427" in body
    assert create.call_count == 1
    module.release_attachment_run("html-report-retry")


@pytest.mark.parametrize(
    ("content", "extra", "themed"),
    [
        ("# 升级指南\n\n## 准备\n\n检查容量。\n\n## 验证\n\n打开服务页。", {}, True),
        ("<h1>周例会</h1><table><tr><th>事项</th><td>确认排期</td></tr></table>", {}, True),
        ("<html><style>body{color:navy}</style><main>自定义页面</main></html>", {}, False),
        ("<html><body><button>选择</button><script>let count = 0;</script></body></html>", {}, False),
        ("<p>原始代码</p>", {"content_format": "native"}, False),
    ],
)
def test_generated_html_download_uses_web_layout_or_preserves_authored_page(mocker, content, extra, themed):
    from bs4 import BeautifulSoup

    from apps.opspilot.metis.llm.tools.attachment import generate_attachment as module

    asset = SimpleNamespace(attachment_id="a", filename="test.html", mime_type="text/html", id=1)
    create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
    mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
    module.generate_attachment_file.invoke(
        {"filename": "test.html", "file_type": "html", "content": content, **extra},
        {"configurable": {"execution_id": "run"}},
    )
    html = create.call_args.kwargs["content_bytes"].decode()
    if not themed:
        assert html == content
        return
    page = BeautifulSoup(html, "html.parser")
    assert page.select_one('meta[name="viewport"]') and page.style
    if content.startswith("#"):
        assert page.title.string == page.h1.string == "升级指南"
        assert [page.select_one(a["href"]).text for a in page.select("nav a")] == ["准备", "验证"]
        assert page.select_one("article").find(string="打开服务页。")
    else:
        assert page.select_one(".table-scroll table td").text == "确认排期"


@pytest.mark.asyncio
async def test_attachment_only_step_ends_after_current_successful_tool_call():
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.tools import tool

    from apps.opspilot.metis.llm.middleware.tool_runtime import AttachmentStepFinishMiddleware

    @tool
    def generate_attachment_file() -> dict:
        """Publish the completed file."""
        return {"filename": "report.html", "file_url": "/download", "attachment_asset_id": 5}

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    finish = AttachmentStepFinishMiddleware()
    finish.enabled = True
    model = Model(
        responses=[
            AIMessage(content="", tool_calls=[{"name": "generate_attachment_file", "args": {}, "id": "new"}]),
            AIMessage(content="多余的模型调用"),
        ]
    )
    agent = create_agent(model=model, tools=[generate_attachment_file], middleware=[finish])
    result = await agent.ainvoke({"messages": [HumanMessage(content="生成 HTML 报告")]})
    assert result["messages"][-2].name == "generate_attachment_file"
    assert result["messages"][-1].content == "文件已生成，可以下载。"
    assert model.i == 1

    # 下一步保留生成记录，也必须能继续执行模型；重复/失败的回执不能宣告完成。
    published = result["messages"][-2]
    assert finish.before_model({"messages": [published, HumanMessage(content="下一步")]}, None) is None
    for receipt in (
        ToolMessage(name="generate_attachment_file", content='{"skipped":true}', tool_call_id="duplicate"),
        ToolMessage(name="generate_attachment_file", content='{"filename":"x","file_url":"/x"}', status="error", tool_call_id="failed"),
    ):
        assert finish.before_model({"messages": [receipt]}, None) is None
    finish.enabled = False
    assert finish.before_model({"messages": [published]}, None) is None
