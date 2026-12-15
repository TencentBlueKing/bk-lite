import json
import re
from pathlib import Path

PACKETBEAT_COLLECTOR_DEFINITION = Path(__file__).resolve().parents[1] / "support-files" / "collectors" / "Packetbeat.json"
ARM_PAGE_SIZES = (4096, 16384, 65536)


def afpacket_layout(snaplen, page_size):
    """Packetbeat 9.1.5 afpacketComputeSize 的帧大小和块大小。块大小必须能被页大小整除。"""
    if snaplen < page_size:
        frame_size = page_size // (page_size // snaplen)
    else:
        frame_size = (snaplen // page_size + 1) * page_size
    return frame_size, frame_size * 128


def _interface_value(config, key):
    match = re.search(rf"^packetbeat\.interfaces\.{key}:\s*(\S+)\s*$", config, re.M)
    return match.group(1) if match else None


def test_linux_packetbeat_afpacket_block_aligns_on_large_pages():
    collectors = json.loads(PACKETBEAT_COLLECTOR_DEFINITION.read_text(encoding="utf-8"))
    linux = [collector for collector in collectors if collector["node_operating_system"] == "linux"]

    assert [collector["id"] for collector in linux] == ["Packetbeat_linux", "Packetbeat_linux_arm64"]
    for collector in linux:
        config = collector["default_config"]["nats"]
        snaplen = int(_interface_value(config, "snaplen"))
        assert _interface_value(config, "type") == "af_packet"
        assert snaplen == 2048
        for page_size in ARM_PAGE_SIZES:
            _, block_size = afpacket_layout(snaplen, page_size)
            assert block_size % page_size == 0, (collector["id"], page_size, block_size)

    assert afpacket_layout(1514, 65536) == (1524, 195072)
    assert 195072 % 65536 != 0
    assert afpacket_layout(1514, 16384) == (1638, 209664)
    assert 209664 % 16384 != 0
    # 4KB 页上 1514 和 2048 算出同一套环，x86 改 snaplen 不改变抓包槽位。
    assert afpacket_layout(1514, 4096) == afpacket_layout(2048, 4096) == (2048, 262144)


def test_windows_packetbeat_does_not_select_af_packet():
    collectors = json.loads(PACKETBEAT_COLLECTOR_DEFINITION.read_text(encoding="utf-8"))
    windows = [collector for collector in collectors if collector["node_operating_system"] == "windows"]

    assert [collector["id"] for collector in windows] == ["Packetbeat_windows"]
    config = windows[0]["default_config"]["nats"]
    assert _interface_value(config, "snaplen") == "1514"
    assert _interface_value(config, "type") is None
