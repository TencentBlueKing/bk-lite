"""Model-facing references for the current upload and its scoped sandbox reader."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct
from apps.opspilot.services.chat_attachment_service import compose_user_message
from apps.opspilot.services.pi_tools import ToolSession
from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY, issue_attachment_grant
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox
from apps.opspilot.tests.pi_business import _request

pytestmark = pytest.mark.unit
QUESTION = "保留我写的 [文件: 示意.txt]，统计上传的数据"
BODY = "item,qty\nspares,45012\n"


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "private-source"
    path.write_text(BODY)
    return {"id": "upload-47", "name": "备 件.csv", "url": path.as_uri(), "size": path.stat().st_size}


def test_reader_opens_scoped_original_in_python_and_still_works_as_cli(source):
    sandbox = PythonSandbox(attachments=[source])
    try:
        result = sandbox.execute("from attachments.read import attachment_path\nattachment_path('upload-47').read_text()")
        assert result.strip() == BODY.strip()
        assert sandbox.execute_command("python attachments/read.py upload-47").exit_code == 0
        missing = sandbox.execute("from attachments.read import attachment_path\nattachment_path('upload-12')")
        assert "附件读取失败" in missing and "private-source" not in missing
    finally:
        sandbox.close()


@pytest.fixture
def make_session(source, mocker):
    mocker.patch("apps.opspilot.services.pi_tools.BusinessTools.setup", new_callable=AsyncMock)
    mocker.patch("apps.opspilot.services.pi_tools.BusinessTools._build_knowledge_retrieve_tool", return_value=None)

    def build(*, tools=(python_execute_direct,), suffix="", expired=False, mixed=False, approval=False):
        upload = SimpleNamespace(id=47, owner_key="user", team_id="7", original_name=source["name"], mime_type="text/csv", parsed_text=BODY)
        uploads = [upload]
        if mixed:
            uploads.append(SimpleNamespace(id=38, owner_key="user", team_id="7", original_name="图.png", mime_type="image/png"))
        text, _ = compose_user_message(QUESTION, uploads, token_budget=1000, per_file_cap=1000, include_images=False)
        token = issue_attachment_grant(owner_key="user", team_id="7", attachments=uploads, document_turn=(QUESTION, text))
        history = dict(source, id="upload-19")
        entries = [history] if expired else [history, source]
        if mixed:
            entries.append(dict(source, id="upload-38", name="图.png"))
        mocker.patch("apps.opspilot.services.python_sandbox.attachments.resolve_attachment_grant", return_value=entries)
        request = _request(user_message=text + suffix, extra_config={ATTACHMENT_GRANT_KEY: token}, approval_config={"enabled": approval})
        session = ToolSession(request, AsyncMock())
        session.business._extra_config = None
        session.business.tools = list(tools)
        return session

    return build


@pytest.mark.asyncio
async def test_direct_python_reads_current_upload_without_copying_body_or_history(make_session):
    async with make_session() as session:
        assert QUESTION in session.model_input and "备 件.csv" in session.model_input
        assert "upload-47" in session.model_input and "upload-19" not in session.model_input
        assert "45012" not in session.model_input and "private-source" not in session.model_input
        assert "45012" in session.request.user_message
        assert any(tool["name"] == "python_execute_direct" and tool["active"] for tool in session.tools)
        assert "from attachments.read import attachment_path" in session.system_prompt
        code = "from attachments.read import attachment_path\nattachment_path('upload-47').read_text().splitlines()[-1]"
        result = await session.call("python_execute_direct", {"code": code}, "read-upload")
        assert not result["error"] and "spares,45012" in result["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options",
    [
        {"tools": ()},
        {"tools": [python_execute_direct.model_copy(update={"func": lambda code: code})]},
        {"approval": True},
        {"suffix": "\n<current_page>more</current_page>"},
        {"expired": True},
        {"mixed": True},
    ],
)
async def test_inline_body_preserved_without_unambiguous_current_documents(make_session, options):
    async with make_session(**options) as session:
        assert session.model_input == session.request.user_message and "45012" in session.model_input
