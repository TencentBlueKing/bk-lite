"""Linux Vector Trap 处理段在节点同版本 Vector 上的执行结果。"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

VECTOR_PATH = Path(__file__).resolve().parents[1] / "support-files" / "collectors" / "Vector.json"
# 节点上跑的是 fusion-collector 里的 vector-real（0.34），不是日志中心的 0.48 镜像。
COLLECTOR_IMAGE = "bk-lite.tencentcloudcr.com/bklite/bklite/fusion-collector:latest"
VECTOR_BIN = "/opt/fusion-collectors/bin/vector-real"
NODE_IP = "172.19.0.5"
CLOUD_REGION = "7"
WRAPPER = "<13>Dec 16 14:24:09 snmptrapd: "

# 前四条是本机 snmptrapd 实收原文（2026-12-16，发送端 172.19.0.4）。
CASES = [
    (
        "v2c_direct",
        (
            "bklite-dev-stargazer.bklite-dev\nUDP: [172.19.0.4]:55255->[172.19.0.5]:162\n"
            "sysUpTimeInstance 0:0:00:00.00\nsnmpTrapOID.0 linkDown\nifIndex.3 3\nsysName.0 trap-v2c-direct"
        ),
        "172.19.0.4",
        "",
    ),
    (
        "v2c_via_forwarder",
        (
            "bklite-dev-stargazer.bklite-dev\nUDP: [172.19.0.4]:32856->[172.19.0.5]:162\n"
            "sysUpTimeInstance 0:0:00:00.00\nsnmpTrapOID.0 linkDown\nifIndex.3 3\n"
            "sysName.0 trap-v2c-forwarded\nsnmpTrapAddress.0 192.168.50.21"
        ),
        "172.19.0.4",
        "192.168.50.21",
    ),
    (
        "v1_zero_agent_addr",
        (
            "bklite-dev-stargazer.bklite-dev\nUDP: [172.19.0.4]:37695->[172.19.0.5]:162\n"
            "sysUpTimeInstance 0:0:00:00.00\nsnmpTrapOID.0 linkDown\nifIndex.3 3\n"
            'sysName.0 trap-v1\nsnmpTrapCommunity.0 "public"\nsnmpTrapEnterprise.0 snmpTraps'
        ),
        "172.19.0.4",
        "",
    ),
    (
        "v1_agent_addr",
        (
            "bklite-dev-stargazer.bklite-dev\nUDP: [172.19.0.4]:50188->[172.19.0.5]:162\n"
            "sysUpTimeInstance 0:0:00:00.00\nsnmpTrapOID.0 linkDown\n"
            "sysName.0 trap-v1-agentaddr\nsnmpTrapAddress.0 192.168.50.31\n"
            'snmpTrapCommunity.0 "public"\nsnmpTrapEnterprise.0 snmpTraps'
        ),
        "172.19.0.4",
        "192.168.50.31",
    ),
    ("udp_without_destination", "<UNKNOWN>\nUDP: [192.0.2.6]:40000\nsnmpTrapOID.0 linkUp", "192.0.2.6", ""),
    (
        "udp_ipv6",
        "<UNKNOWN>\nUDP/IPv6: [2001:db8::1]:40000->[2001:db8::2]:162\nsnmpTrapOID.0 linkUp",
        "2001:db8::1",
        "",
    ),
    ("tcp", "<UNKNOWN>\nTCP: [192.0.2.7]:40000->[192.0.2.2]:162\nsnmpTrapOID.0 linkUp", "192.0.2.7", ""),
    (
        "mib_qualified_agent_addr",
        "<UNKNOWN>\nUDP: [192.0.2.9]:40000->[192.0.2.2]:162\nSNMP-COMMUNITY-MIB::snmpTrapAddress.0 = IpAddress: 192.0.2.20",
        "192.0.2.9",
        "192.0.2.20",
    ),
    (
        "numeric_agent_addr_without_mib",
        "<UNKNOWN>\nUDP: [192.0.2.9]:40000->[192.0.2.2]:162\niso.3.6.1.6.3.18.1.3.0 192.0.2.21",
        "192.0.2.9",
        "192.0.2.21",
    ),
    (
        "numeric_agent_addr_leading_dot",
        "<UNKNOWN>\nUDP: [192.0.2.9]:40000->[192.0.2.2]:162\n.1.3.6.1.6.3.18.1.3.0 192.0.2.22",
        "192.0.2.9",
        "192.0.2.22",
    ),
    (
        "invalid_agent_addr",
        "<UNKNOWN>\nUDP: [192.0.2.9]:40000->[192.0.2.2]:162\nsnmpTrapAddress.0 not-an-ip",
        "192.0.2.9",
        "",
    ),
    ("invalid_transport_bracket", "<UNKNOWN>\nUDP: [not-an-ip]:40000->[192.0.2.2]:162\nsnmpTrapOID.0 linkDown", "", ""),
    ("missing_transport_line", "garbage without transport line", "", ""),
]


def _trap_program():
    collectors = json.loads(VECTOR_PATH.read_text())
    add_config = next(item for item in collectors if item["id"] == "Vector_linux")["default_config"]["add_config"]
    block = add_config[add_config.index("[transforms.snmp_trap_parse]") : add_config.index("[sinks.snmp_trap_nats]")]
    marker = "source = '''\n"
    start = block.index(marker) + len(marker)
    source = block[start : block.index("'''", start)]
    # Sidecar 拉取配置时替换节点占位符；vector vrl 打印的时间戳不是 JSON，去掉后精确比较。
    source = source.replace("${node.ip}", NODE_IP).replace("${node.cloud_region}", CLOUD_REGION)
    return source + "\ndel(.timestamp)\ndel(.received_at)\n"


@pytest.mark.integration
@pytest.mark.slow
def test_node_vector_parses_trap_source_fields():
    if not shutil.which("docker"):
        pytest.skip("Docker 不可用")
    events = [{"message": WRAPPER + body} for _name, body, _source_ip, _agent_addr in CASES]
    completed = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--entrypoint",
            VECTOR_BIN,
            COLLECTOR_IMAGE,
            "vrl",
            _trap_program(),
            "--input",
            "/dev/stdin",
            "--print-object",
        ],
        check=False,
        capture_output=True,
        input="".join(json.dumps(event) + "\n" for event in events),
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    actual = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]

    assert actual == [
        {
            "collector": "Snmptrapd",
            "collect_type": "snmp_trap",
            "event_type": "snmp_trap",
            "node_ip": NODE_IP,
            "cloud_region_id": CLOUD_REGION,
            "message": body,
            "source_ip": source_ip,
            "agent_addr": agent_addr,
        }
        for _name, body, source_ip, agent_addr in CASES
    ]
