from unittest.mock import Mock

import pytest

from apps.opspilot.services import job_tool_service
from apps.opspilot.services.tool_policies.job_confirmation import review_job_followup
from apps.opspilot.tests.test_job_followup_semantics import probe_receipt
from apps.opspilot.tests.test_job_mgmt_tool import _config


@pytest.fixture(autouse=True)
def local_cache(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


def probe(script):
    return {
        "target_source": "manual",
        "target_ids": "3",
        "script_type": "shell",
        "script_content": script,
        "prepare_followup": True,
    }


@pytest.mark.parametrize(
    "script",
    [
        'echo link->$(readlink "$p")',
        "uptime 2>>errors.log",
        "exec 3<>state",
        "printf ok &>summary",
        'printf ok >"/dev/null$file"',
        'echo "$(tool >output)"',
        "echo file#name >log",
        "cat /etc/issue >&target",
        'echo "$(`printf ok >nested`)"',
    ],
)
def test_potential_file_redirect_cannot_create_a_read_only_card(script, mocker):
    mocker.patch.object(job_tool_service, "_custom_target_scope", return_value=("3", {}))
    ask = mocker.patch.object(job_tool_service, "_ask_custom_script")
    result = job_tool_service.run_custom_script(_config("读取节点状态"), **probe(script))
    assert result.get("error") == "preflight_file_redirect"
    ask.assert_not_called()


@pytest.mark.parametrize(
    ("script", "read_only"),
    [
        ('printf "link->%s" "$(readlink "$p")" 2>/dev/null', True),
        ("echo '>' 'plain > text' abc\\>def; status >/dev/null 2>&1", True),
        ("command 3>&1 2>&- >/dev/null; echo ok # ignore >word", True),
        ("status 2> '/dev/null'", True),
        ("touch result > output", False),
    ],
)
def test_ordinary_quoting_and_submitted_operation_still_get_a_card(script, read_only, mocker):
    mocker.patch.object(job_tool_service, "_custom_target_scope", return_value=("3", {}))
    ask = mocker.patch.object(job_tool_service, "_ask_custom_script", return_value={"ask": True})
    result = job_tool_service.run_custom_script(_config("读取状态"), **{**probe(script), "prepare_followup": read_only})
    assert result.get("ask") and ask.call_count == 1


@pytest.mark.asyncio
async def test_followup_review_returns_actionable_feedback_without_requesting_model_approval():
    model = Mock()
    issue = await review_job_followup(
        model,
        ["检查组件托管关系"],
        probe_receipt(90, "component parent is runner"),
        probe("echo link->$(readlink path)"),
    )
    assert issue.kind == "prerequisite" and "重定向" in issue.reason
    model.with_structured_output.assert_not_called()


@pytest.mark.parametrize("decision", ["confirm", "cancel"])
def test_old_probe_card_with_redirect_can_be_cancelled_but_cannot_dispatch(decision, mocker):
    from apps.opspilot.tests.test_job_mgmt_tool import _reply

    args = probe("printf marker>artifact")
    session = "legacy-redirect-card"
    mocker.patch.object(job_tool_service, "_custom_target_scope", return_value=("3", {}))
    checker = mocker.patch.object(job_tool_service, "probe_file_redirect_issue", return_value="")
    issued = job_tool_service.run_custom_script(_config("只读预检", session), **args)
    mocker.stop(checker)
    submit = mocker.patch.object(job_tool_service, "_submit_script")
    reply = _reply("确认执行" if decision == "confirm" else "取消", issued, decision, session)
    result = job_tool_service.run_custom_script(reply, **args)
    if decision == "confirm":
        assert result.get("error") == "preflight_file_redirect"
    else:
        assert result.get("status") == "cancelled"
    submit.assert_not_called()
