import pytest

from apps.opspilot.metis.llm.common.explicit_job_targets import explicit_job_target_refs, mentions_explicit_job_target_batch


@pytest.mark.parametrize(
    ("text", "targets"),
    [
        ("查看10.10.27.54和172.19.0.14的/tmp有哪些文件", ("10.10.27.54", "172.19.0.14")),
        ("请在 A、B、C 上执行脚本", ("A", "B", "C")),
        ("请在 web-a、web-b 这两台主机上执行脚本", ("web-a", "web-b")),
        ("查看 192.0.2.1、192.0.2.2 两台主机的磁盘", ("192.0.2.1", "192.0.2.2")),
        ("对 A、B 执行作业", ("A", "B")),
        ("对A、B执行作业", ("A", "B")),
        ("在 2001:db8::1、[2001:db8::2] 上执行", ("2001:db8::1", "2001:db8::2")),
        ("Run checks on [2001:db8::1] and 2001:db8::2.", ("2001:db8::1", "2001:db8::2")),
        ("在以下主机 A、B 上执行", ("A", "B")),
        ("请在以下两台主机上执行作业：\nA\nB\n来源：节点管理", ("A", "B")),
        ("在 默认容器节点、协和节点、web-03 上查看磁盘", ("默认容器节点", "协和节点", "web-03")),
        ("在 host-a、host-b、host-a 上运行作业", ("host-a", "host-b", "host-a")),
        (
            "Run the disk check on web-01.ops.example, web-02.ops.example, and web-03.ops.example.",
            ("web-01.ops.example", "web-02.ops.example", "web-03.ops.example"),
        ),
        ("On node-a and node-b, run the disk check.", ("node-a", "node-b")),
        ("在 192.0.2.1 上查看磁盘", ()),
        ("从 A、B 把文件复制到 C、D", ()),
        ("比较 A 和 B 上的日志", ()),
        ("在 A 和 B 之间同步配置", ()),
        ("在 A、B 上执行，排除 B", ()),
        ("在 A、B 上执行，除了 B 以外", ()),
        ("在 A、B 上执行，来源：节点管理", ("A", "B")),
        ("Run the check on host-a and host-b, excluding host-b.", ()),
        ("查看日志中 192.0.2.1 和 192.0.2.2 的连接错误", ()),
        ("以下是日志内容：\n主机列表：192.0.2.1、192.0.2.2", ()),
        ("在 /tmp/foo、/tmp/bar 上执行", ()),
        ("在 192.0.2.0/24、198.51.100.0/24 上执行", ()),
        ("`在 A、B 上执行` 是一条例句", ()),
        ("脚本如下：\n```\n在 A、B 上执行\n```\n请分析", ()),
        ("在 A、B 上查看磁盘，再在 C、D 上运行作业", ()),
        ("在 A、B 上执行，C、D 也要执行", ()),
        ("在 A、B 上运行 `echo on X,Y`", ("A", "B")),
        ("主机：第一台、第二台", ("第一台", "第二台")),
        ("主机列表如下：\n- A\n- B\n命令：执行脚本", ("A", "B")),
        ("主机列表：\n节点甲\n运行节点\n执行作业：读取目录", ("节点甲", "运行节点")),
        ("主机列表：\nA\nB\n\nC\nD", ("A", "B", "C", "D")),
        ("Hosts: test-a.ops.example, test-b.ops.example\nRun the disk check", ("test-a.ops.example", "test-b.ops.example")),
        ("目标主机：A、B\n从其中一台复制到外部主机", ()),
    ],
)
def test_explicit_destination_grammar(text, targets):
    assert explicit_job_target_refs(text) == targets


def test_complete_hundred_host_list_without_expansion_or_truncation():
    hosts = tuple(f"node-{number:03}.ops.example" for number in range(1, 101))
    instruction = "请在以下 100 台主机上执行作业：\n" + "\n".join(hosts)
    assert explicit_job_target_refs(instruction) == hosts


@pytest.mark.parametrize(
    ("text", "refs"),
    [
        ("把目标改成 web03", ("web03",)),
        ("把目标改成 web03\n来源：作业管理目标", ("web03",)),
        ("改为在 192.0.2.3 上执行", ("192.0.2.3",)),
        ("目标主机：web03", ("web03",)),
        ("把脚本改成 echo", ()),
        ("改成 web03", ()),
    ],
)
def test_single_target_revision_requires_an_explicit_destination(text, refs):
    assert explicit_job_target_refs(text) == ()
    assert explicit_job_target_refs(text, allow_single=True) == refs


@pytest.mark.parametrize(
    "text",
    [
        "在 A、B 上执行， 但不在 X 上",
        "在 A 上执行作业，再在 B 上执行作业",
        "在 A、B 上查看磁盘，再在 C、D 上运行作业",
        "主机列表：A、",
        "主机列表：node-a, /var/example",
        "主机列表：\n- node-a\n- invalid:host",
        "在 A、bad/host 上执行",
        "在 A、B 这100台主机上执行脚本",
        "在 A 这100台主机上执行脚本",
        "请在以下 100 台主机上执行作业：\nA\nB",
    ],
)
def test_batch_mention_preserves_uncertain_destination_evidence(text):
    assert explicit_job_target_refs(text) == ()
    assert mentions_explicit_job_target_batch(text)


@pytest.mark.parametrize(
    "text",
    [
        "在 A 上执行 ls、pwd",
        "查看 A 的目录、文件和状态",
        "在 A 上检查磁盘，再在 A 上查看内存",
        "对 A 执行作业，核对日志、退出码",
        "Run checks on A, then collect logs.",
        "查看日志中 192.0.2.1 和 192.0.2.2 的状态",
        "以下是日志内容：\n主机列表：192.0.2.1、192.0.2.2",
        "脚本如下：\n```\n在 A、B 上执行\n```\n请分析",
    ],
)
def test_non_batch_text_does_not_look_like_an_explicit_batch(text):
    assert not mentions_explicit_job_target_batch(text)
