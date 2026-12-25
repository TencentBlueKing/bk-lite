from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from apps.opspilot.harness.workspace import Workspace
from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct
from apps.opspilot.metis.llm.tools.shell.shell_tools import shell_execute
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox


@pytest.mark.asyncio
async def test_workspace_guidance_is_lazy():
    config = {"configurable": {}}
    work = await Workspace.for_request(SimpleNamespace(extra_config={}, tools_servers=["python"], user_message=""), config)
    try:
        assert config["configurable"]["python_sandbox"] is work.sandbox
        assert work.sandbox._root is None
        for hint in ("ijson", "PIP_TARGET", "/skills/", "OPSPILOT_WORKSPACE", "目标主机或容器节点的操作只走授权作业工具"):
            assert hint in work.system_prompt
    finally:
        await work.close()


def test_python_tool_uses_run_sandbox_and_fails_closed():
    sandbox = MagicMock()
    sandbox.execute.return_value = "42"
    assert python_execute_direct.invoke({"code": "6 * 7"}, config={"configurable": {"python_sandbox": sandbox}}) == "42"
    sandbox.execute.assert_called_once_with("6 * 7")
    assert "执行环境不可用" in python_execute_direct.invoke({"code": "import os"}, config={"configurable": {}})


def test_offloaded_result_to_local_execution_tools():
    sandbox = PythonSandbox()
    try:
        payload = "[" + ",".join('{"value": 2}' for _ in range(1000)) + "]"
        result = Workspace(sandbox).offload("call-chain", payload, 1000)
        assert "/large_tool_results/call-chain" in result
        assert len(result) < len(payload)
        config = {"configurable": {"python_sandbox": sandbox}}
        path = "large_tool_results/call-chain"
        code = f'import json\nwith open({path!r}) as f: rows = json.load(f)\nsum(row["value"] for row in rows)'
        assert python_execute_direct.invoke({"code": code}, config=config) == "2000"
        assert int(shell_execute.invoke({"commands": [f"wc -c < {path}"]}, config=config)) == len(payload.encode("utf-8"))
    finally:
        sandbox.close()


def _pdf_bytes():
    import pymupdf

    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 50), "Sandbox PDF")
        return doc.tobytes()


@pytest.mark.parametrize("type_args", [{"file_type": "pdf"}, {}], ids=["explicit", "inferred"])
def test_attachment_tool_publishes_sandbox_bytes(mocker, type_args):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    sandbox = MagicMock()
    sandbox.read_workspace_file.return_value = _pdf_bytes()
    asset = SimpleNamespace(attachment_id="a", filename="report.pdf", mime_type="application/pdf", id=5)
    mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
    create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
    mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
    result = module.generate_attachment_file.invoke(
        {"filename": "report.pdf", "sandbox_path": "/workspace/report.pdf", **type_args},
        config={"configurable": {"execution_id": "run", "python_sandbox": sandbox}},
    )
    assert result["file_url"] == "/download"
    assert create.call_args.kwargs["filename"] == "report.pdf"
    assert create.call_args.kwargs["content_bytes"] == sandbox.read_workspace_file.return_value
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


@pytest.mark.parametrize(
    ("type_args", "path", "priors"),
    [
        ({"file_type": "pdf"}, "report.txt", []),
        ({}, "report.txt", []),
        ({"file_type": "txt"}, "report.pdf", []),
        ({}, "report.pdf", ["report_v1.0.docx"]),
    ],
)
def test_attachment_tool_rejects_mismatched_sandbox_file(mocker, type_args, path, priors):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    sandbox = MagicMock()
    mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
    with pytest.raises(ValueError, match="扩展名"):
        module.generate_attachment_file.invoke(
            {"filename": "report.pdf", "sandbox_path": f"/workspace/{path}", **type_args},
            config={"configurable": {"execution_id": "run", "python_sandbox": sandbox, "prior_attachment_filenames": priors}},
        )
    sandbox.read_workspace_file.assert_not_called()


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ({"filename": "notes.txt", "content": "hello"}, "notes.md"),
        ({"filename": "notes.txt", "content": "hello", "file_type": ""}, "notes.txt"),
        ({"filename": "notes", "sandbox_path": "/workspace/source.md"}, "notes.md"),
        ({"filename": "notes.CSV", "sandbox_path": "/workspace/source.csv"}, "notes.CSV"),
    ],
)
def test_attachment_type_defaults(mocker, args, expected):
    from apps.opspilot.metis.llm.tools.attachment import generate_attachment as module

    sandbox = MagicMock()
    sandbox.read_workspace_file.return_value = b"hello"
    asset = SimpleNamespace(attachment_id="a", filename=expected, mime_type="text/plain", id=5)
    mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
    create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
    mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
    module.generate_attachment_file.invoke(args, config={"configurable": {"execution_id": "run", "python_sandbox": sandbox}})
    assert create.call_args.kwargs["filename"] == expected
    assert create.call_args.kwargs["content_bytes"] == b"hello"


@pytest.mark.parametrize("type_args", [{"file_type": "pdf"}, {}], ids=["explicit", "inferred"])
def test_real_sandbox_to_attachment_preserves_binary(mocker, type_args):
    import importlib

    module = importlib.import_module("apps.opspilot.metis.llm.tools.attachment.generate_attachment")
    sandbox = PythonSandbox()
    try:
        payload = _pdf_bytes()
        sandbox.write_workspace_file(sandbox.workspace + "/report.pdf", payload)
        asset = SimpleNamespace(attachment_id="a", filename="report.pdf", mime_type="application/pdf", id=5)
        mocker.patch.object(module, "build_workflow_attachment_id", return_value="a")
        create = mocker.patch.object(module, "create_workflow_attachment_asset", return_value=asset)
        mocker.patch.object(module, "build_signed_attachment_download_url", return_value="/download")
        result = module.generate_attachment_file.invoke(
            {"filename": "report.pdf", "sandbox_path": sandbox.workspace + "/report.pdf", **type_args},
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


@pytest.mark.asyncio
async def test_skill_listing_and_read_use_virtual_paths():
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    sandbox = PythonSandbox()
    backend = LocalSkillBackend(sandbox)
    work = Workspace(sandbox, backend)
    try:
        host = sandbox.workspace + "/skills/demo/SKILL.md"
        assert await work.invoke("write_file", {"file_path": host, "content": "draw"}) == "/skills/demo/SKILL.md"
        assert await work.invoke("ls", {"path": "/skills"}) == "/skills/demo/"
        assert await work.invoke("read_file", {"file_path": host}) == "draw"
        with pytest.raises(ValueError):
            await work.invoke("read_file", {"file_path": "/skills/../outside.txt"})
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
        sandbox.write_workspace_file("/ppt-workspace/projects/demo/svg_output/01.svg", b"<svg/>")
        page = Path(sandbox.workspace) / "ppt-workspace" / "projects" / "demo" / "svg_output" / "01.svg"
        assert page.read_text(encoding="utf-8").startswith("<svg")
    finally:
        sandbox.close()


def test_formal_skill_builder_uses_same_workspace_as_python(mocker, tmp_path):
    from apps.opspilot.metis.llm.chain.skill_sandbox import SkillSandboxMixin
    from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

    node = SkillSandboxMixin()
    mocker.patch.object(node, "_load_skill_package_runtime_params", return_value=({}, []))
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


@pytest.mark.asyncio
async def test_workspace_cleanup_on_setup_failure_preserves_exception(mocker):
    request = SimpleNamespace(extra_config={}, user_message="", tools_servers=[])
    error = ValueError("setup")
    mocker.patch.object(Workspace, "_resolve_skill_packages", side_effect=error)
    config = {"configurable": {}}
    with pytest.raises(ValueError) as caught:
        await Workspace.for_request(request, config)
    assert caught.value is error
    assert config["configurable"]["python_sandbox"]._closed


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
    from apps.opspilot.services.attachment_verification import verify_document
    from apps.opspilot.services.ppt_master_runtime import discard_ppt_run, inspect_ppt_run, materialize_ppt_export, newest_export_pptx

    monkeypatch.setenv("OPSPILOT_PPT_TMP_ROOT", str(tmp_path))
    package_root = Path(__file__).resolve().parents[1] / "support-files" / "skill_packages" / "ppt-master"
    package = {"package_id": "ppt-master", "name": "ppt-master", "extracted_root": package_root}
    request = SimpleNamespace(extra_config={}, thread_id="ppt-workspace-test")
    node = SkillSandboxMixin()
    mocker.patch.object(node, "_load_skill_package_runtime_params", return_value=({}, []))
    sandbox = PythonSandbox()
    try:
        _, _, directory = node._build_skill_backend_and_sources(request, packages=[package], sandbox=sandbox)
        for number in range(1, 4):
            svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720">'
                '<rect width="1280" height="720" fill="#fff"/>'
                f'<text x="80" y="150" font-size="42" font-family="Microsoft YaHei">本地验证 {number}</text></svg>'
            )
            sandbox.write_workspace_file(f"/ppt-workspace/projects/demo/svg_output/slide_{number:02}.svg", svg.encode())
        assert inspect_ppt_run(Path(directory), sandbox=sandbox) == (False, 3)
        host_exec = mocker.patch("apps.opspilot.services.ppt_master_runtime.subprocess.run", side_effect=AssertionError("host exporter used"))
        execution = mocker.spy(sandbox, "execute_command")
        assert materialize_ppt_export(sandbox, Path(directory)) == "exported", execution.spy_return.output
        host_exec.assert_not_called()
        mocker.stop(host_exec)
        data = newest_export_pptx(Path(directory)).read_bytes()
        verify_document(data, "pptx", expected={"slides": 3})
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
