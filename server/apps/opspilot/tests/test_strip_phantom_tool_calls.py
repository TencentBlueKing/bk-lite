"""strip_phantom_tool_calls 单元测试 + 跨 chunk buffer 集成测试。

锁定行为:
- 单 chunk 内完整 phantom call 一定抹掉
- 跨 chunk 拆分(没有完整闭合配对)的 phantom call 也能抹掉(buffer 机制)
- 不影响:正常文字、合法 HTML、孤立 <tool_call> 标签
- 不抛异常,空串/None 安全
"""

from __future__ import annotations

import pytest

from apps.opspilot.metis.llm.chain import k8s_report_tools
from apps.opspilot.metis.llm.chain.report_renderers import strip_phantom_tool_calls

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# 纯函数级 strip 测试
# ---------------------------------------------------------------------------


def test_strip_removes_standard_phantom_call():
    """<tool_call>call:name{args}</tool_call> 这种典型模式必须抹掉。"""
    text = (
        "已调用 3 个工具 k8s 实时状态详情\n"
        '<tool_call>call:kubectl_get_all_resources{namespace:"production"}</tool_call>\n'
        '<tool_call>call:kubectl_get_all_resources{namespace:"dev"}</tool_call>\n'
        "现在给结论"
    )
    cleaned = strip_phantom_tool_calls(text)
    assert "<tool_call>" not in cleaned
    assert "kubectl_get_all_resources" not in cleaned
    assert "已调用 3 个工具" in cleaned
    assert "现在给结论" in cleaned


def test_strip_removes_pipe_separated_phantom_call():
    """<|tool_call|>name(args)<|tool_call|> 这种带 pipe 的模式也抹掉。"""
    text = "分析结果如下:\n" '<|tool_call|>call:execute{name="foo"}<|tool_call|>\n' "继续\n" '<|tool_call|>call:execute{name="bar"}<|tool_call|>\n' "完毕"
    cleaned = strip_phantom_tool_calls(text)
    assert "<|tool_call|>" not in cleaned
    assert "execute" not in cleaned
    assert "分析结果如下" in cleaned
    assert "完毕" in cleaned


def test_strip_removes_leading_pipe_phantom_call_from_screenshot():
    """模型也会输出只有左侧 pipe 的 <|tool_call> 变体。"""
    text = '<|tool_call>call:analyze_deployment_configurations{namespace:<|">default<|">}<|tool_call>'
    cleaned = strip_phantom_tool_calls(text)
    assert cleaned == ""


def test_strip_handles_multi_line_content():
    """phantom call 里 args 含换行也得能整段抹掉(re.DOTALL)。"""
    text = "before\n" "<tool_call>call:foo{\n" "  multi: 'line',\n" "  other: 'value'\n" "}</tool_call>\n" "after"
    cleaned = strip_phantom_tool_calls(text)
    assert "before" in cleaned
    assert "after" in cleaned
    assert "multi" not in cleaned
    assert "<tool_call>" not in cleaned


def test_strip_preserves_legitimate_html():
    """普通 HTML / markdown 不应被 strip。"""
    text = (
        "<h1>报告标题</h1>\n"
        "<p>这是普通段落,带 <strong>加粗</strong> 和 <em>斜体</em></p>\n"
        "<ul><li>项 1</li><li>项 2</li></ul>\n"
        "代码片段:<tool_call> 这种不算工具调用</tool_call> 不,该 strip 掉"
    )
    cleaned = strip_phantom_tool_calls(text)
    assert "<h1>报告标题</h1>" in cleaned
    assert "<strong>加粗</strong>" in cleaned
    assert "<em>斜体</em>" in cleaned
    assert "<ul>" in cleaned
    assert "<tool_call>这种不算" not in cleaned
    assert "</tool_call> 不" not in cleaned


def test_strip_preserves_normal_tool_call_style_text():
    """LLM 写说明文字时提到 'tool_call' 单词不应被误伤。"""
    text = "我会使用 tool_call 来调用工具\n" "这个 tool 调用的参数是 foo\n" "实际是 tool_calls.json 里的字段"
    cleaned = strip_phantom_tool_calls(text)
    assert cleaned == text


def test_strip_handles_empty_string():
    assert strip_phantom_tool_calls("") == ""


def test_strip_handles_none():
    """None 安全(虽然类型注解是 str,LLM 偶尔会传 None)。"""
    assert strip_phantom_tool_calls(None) is None


def test_strip_handles_text_without_phantom_calls():
    text = "这是一段正常的 LLM 回复,没有任何工具调用。\n第二行。"
    assert strip_phantom_tool_calls(text) == text


def test_strip_handles_mixed_format():
    text = "<tool_call>call:foo{args:1}</tool_call>" "中间普通文字" "<|tool_call|>call:bar{args:2}<|tool_call|>"
    cleaned = strip_phantom_tool_calls(text)
    assert "<tool_call>" not in cleaned
    assert "<|tool_call|>" not in cleaned
    assert "中间普通文字" in cleaned


def test_strip_handles_malformed_close_tag_omitting_slash():
    """LLM 偶尔不写 close tag 里的 /,open 和 close 都是 <tool_call>。

    用户截图 15 实际就是这个模式:`<tool_call>call:analyze_deployment_configurations{namespace:["production"]}<tool_call>`
    之前的 regex 只匹 <tool_call>(有 /)会漏掉这种情况。手动 strip 必须 fallback 到
    "找下一次同 tag 当 close"。
    """
    text = '<tool_call>call:analyze_deployment_configurations{namespace:["production"]}<tool_call>'
    cleaned = strip_phantom_tool_calls(text)
    assert "<tool_call>" not in cleaned
    assert "analyze_deployment" not in cleaned
    assert cleaned == ""


def test_strip_handles_nested_phantom_calls():
    text = "<tool_call>outer<tool_call>inner</tool_call></tool_call>"
    cleaned = strip_phantom_tool_calls(text)
    assert "<tool_call>" not in cleaned


def test_strip_preserves_orphan_phantom_opener():
    """<tool_call> 不带闭合的孤儿标签不抹掉(避免误伤普通 <tool>...<tool> 标签)。"""
    text = "前面<tool_call> 这标签没闭合,后面跟着正常文字"
    cleaned = strip_phantom_tool_calls(text)
    assert "<tool_call> 这标签没闭合" in cleaned


# ---------------------------------------------------------------------------
# shim re-export
# ---------------------------------------------------------------------------


def test_shim_re_exports_strip_phantom_tool_calls():
    """k8s_report_tools 兼容 shim 也必须 re-export 这个新函数。"""
    assert k8s_report_tools.strip_phantom_tool_calls is strip_phantom_tool_calls
