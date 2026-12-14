import pytest

from apps.opspilot.services.job_task_title import resolve_job_title


def test_safe_generated_title_does_not_need_to_appear_verbatim_in_user_request():
    title = resolve_job_title(
        "  探查 widget 运行环境  ",
        user_text="重启 widget 并查看状态",
        pending_title="",
        phase="preflight",
        script="ps -e -o pid,ppid,comm",
    )

    assert title == "探查 widget 运行环境"


def test_explicit_user_title_and_already_confirmed_title_keep_their_names():
    explicit = "变更审批记录所列生产运维窗口中的组件挂载检查及节点状态复核与本轮发布前的只读核验作业记录并保留结果"
    assert (
        resolve_job_title(
            explicit,
            user_text=f"把作业命名为「{explicit}」",
            pending_title="",
            phase="operation",
            script="componentctl status widget",
        )
        == explicit
    )
    assert resolve_job_title(explicit, user_text="检查组件", pending_title="", phase="operation", script="componentctl status widget") == "执行运维脚本"
    assert (
        resolve_job_title(
            "Python Runtime Check",
            user_text="把作业命名为 Python Runtime Check",
            pending_title="",
            phase="operation",
            script="python -V",
        )
        == "Python Runtime Check"
    )
    assert (
        resolve_job_title(
            "本轮改写的标题",
            user_text="确认执行",
            pending_title="已确认的作业标题",
            phase="operation",
            script="componentctl status widget",
        )
        == "已确认的作业标题"
    )


@pytest.mark.parametrize(
    ("phase", "expected"),
    [
        ("preflight", "环境预检"),
        ("supplement", "执行方式补查"),
        ("operation", "执行运维脚本"),
    ],
)
def test_missing_title_has_a_stable_fallback_for_its_phase(phase, expected):
    assert resolve_job_title("", user_text="重启 widget 并查看状态", pending_title="", phase=phase, script="componentctl status widget") == expected
    assert resolve_job_title("自定义脚本", user_text="重启 widget 并查看状态", pending_title="", phase=phase, script="") == expected


@pytest.mark.parametrize(
    "candidate",
    [
        "查询组件\n重启组件",
        "检查\u200b状态",
        "查看 https://example.invalid 服务信息",
        "token=fixture-only",
        "Bearer sample-bearer-token",
        "组件 `date` 状态",
        "componentctl status widget",
        "初始化环境 " * 15,
    ],
)
def test_unsafe_or_unbounded_generated_title_uses_phase_fallback(candidate):
    assert resolve_job_title(candidate, user_text="查询 widget", pending_title="", phase="supplement", script="componentctl list") == "执行方式补查"


def test_a_script_line_cannot_be_copied_into_the_title():
    assert (
        resolve_job_title(
            "custom-tool report status",
            user_text="核验 widget",
            pending_title="",
            phase="operation",
            script="set -e\ncustom-tool report status",
        )
        == "执行运维脚本"
    )


def test_even_an_explicit_title_cannot_include_an_assigned_credential():
    assert resolve_job_title("密码：fixture-only", user_text="将作业命名为 密码：fixture-only", pending_title="", phase="operation", script="") == "执行运维脚本"


@pytest.mark.parametrize("proposed", ["", "自定义脚本", "执行运维脚本", "运维任务"])
def test_formal_title_can_use_the_original_task_when_proposal_is_missing_or_generic(proposed):
    title = resolve_job_title(
        proposed,
        user_text="确认执行",
        pending_title="",
        phase="operation",
        script="componentctl restart widget",
        task_requests=("在Linux系统上进行重启widget服务并自动查看服务运行状态的运维任务。",),
    )
    assert title == "重启 widget 服务并核验状态"


def test_formal_fallback_also_describes_unrelated_operations():
    assert (
        resolve_job_title(
            "",
            user_text="确认执行",
            pending_title="",
            phase="operation",
            script="",
            task_requests=("重启 billing-api", "请帮我部署 billing-api 并检查运行状态。"),
        )
        == "部署 billing-api 并检查运行状态"
    )


@pytest.mark.parametrize(
    "task_request",
    [
        "重启组件\n并检查状态",
        "运行 systemctl restart ssh",
        "运行 custom-tool report status",
        "检查 https://example.invalid 的状态",
        "重启组件，使用密码 fixture-only",
        "重启组件，token=fixture-only",
        "重启组件 `date`",
        "重启组件。记录附带的临时文本",
        "检查 " + "组件状态与部署条件" * 15,
    ],
)
def test_request_fallback_does_not_copy_unsafe_or_overlong_text(task_request):
    assert (
        resolve_job_title(
            "",
            user_text="确认执行",
            pending_title="",
            phase="operation",
            script="",
            task_requests=(task_request,),
        )
        == "执行运维脚本"
    )


def test_request_fallback_does_not_override_approved_or_explicit_or_probe_titles():
    context = {
        "user_text": "把作业命名为 执行运维脚本",
        "script": "componentctl restart widget",
        "task_requests": ("重启 widget 服务",),
    }
    assert resolve_job_title("执行运维脚本", pending_title="", phase="operation", **context) == "执行运维脚本"
    assert resolve_job_title("", pending_title="已确认标题", phase="operation", **context) == "已确认标题"
    assert resolve_job_title("", pending_title="", phase="preflight", **context) == "环境预检"
    assert resolve_job_title("", pending_title="", phase="supplement", **context) == "执行方式补查"
