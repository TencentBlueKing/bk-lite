"""配置采集对象树展示名覆盖（不改存储中文身份）。"""

import pytest

from apps.cmdb.constants.constants import COLLECT_OBJ_TREE
from apps.cmdb.language.service import apply_collect_tree_translations, overlay_collect_digest_message, present_collect_digest
from apps.core.utils.loader import LanguageLoader

pytestmark = pytest.mark.unit


def test_apply_collect_tree_translations_overlays_group_name_and_plugin_desc():
    tree = [
        {
            "id": "k8s",
            "name": "容器",
            "children": [
                {
                    "id": "k8s_cluster",
                    "name": "K8S",
                    "desc": "采集k8s集群核心对象node节点、命名空间、工作负载、pod",
                    "tag": ["apiserver"],
                }
            ],
        }
    ]

    result = apply_collect_tree_translations(tree, "en")

    assert result[0]["name"] == "Container"
    assert result[0]["children"][0]["name"] == "K8S"
    assert "Collect" in result[0]["children"][0]["desc"]
    assert "命名空间" not in result[0]["children"][0]["desc"]


def test_apply_collect_tree_translations_keeps_unknown_and_user_content():
    tree = [
        {
            "id": "custom_group",
            "name": "我的分类",
            "children": [
                {
                    "id": "custom_plugin",
                    "name": "自定义插件",
                    "desc": "用户自己写的说明",
                    "tag": ["国产"],
                }
            ],
        }
    ]

    result = apply_collect_tree_translations(tree, "en")

    assert result[0]["name"] == "我的分类"
    assert result[0]["children"][0]["name"] == "自定义插件"
    assert result[0]["children"][0]["desc"] == "用户自己写的说明"
    assert result[0]["children"][0]["tag"] == ["Domestic"]


def test_apply_collect_tree_translations_zh_keeps_community_identity():
    tree = [
        {
            "id": "host_manage",
            "name": "主机逻辑主机",
            "children": [{"id": "host", "name": "主机", "desc": "采集操作系统基础信息CPU内存等"}],
        }
    ]

    result = apply_collect_tree_translations(tree, "zh-CN")

    assert result[0]["name"] == "主机逻辑主机"
    assert result[0]["children"][0]["name"] == "主机"


def test_collect_language_covers_community_tree():
    en = LanguageLoader("cmdb", "en").translations
    zh = LanguageLoader("cmdb", "zh-Hans").translations
    groups = en.get("COLLECT_GROUP") or {}
    plugins = en.get("COLLECT_PLUGIN") or {}
    zh_groups = zh.get("COLLECT_GROUP") or {}
    zh_plugins = zh.get("COLLECT_PLUGIN") or {}

    missing = []
    for group in COLLECT_OBJ_TREE:
        gid = group["id"]
        if gid not in groups or gid not in zh_groups:
            missing.append(f"GROUP.{gid}")
        for child in group.get("children") or []:
            pid = child["id"]
            en_plugin = plugins.get(pid) or {}
            zh_plugin = zh_plugins.get(pid) or {}
            if not en_plugin.get("name") or not en_plugin.get("desc"):
                missing.append(f"PLUGIN.en.{pid}")
            if not zh_plugin.get("name") or not zh_plugin.get("desc"):
                missing.append(f"PLUGIN.zh.{pid}")

    assert missing == []
    assert groups["host_manage"] == "Logical Host"
    assert plugins["k8s_cluster"]["desc"].startswith("Collect")


@pytest.mark.parametrize(
    ("message", "english"),
    [
        (
            "IP 扫描未执行探活：所选网段没有可扫描地址，本次未发送 ICMP",
            "IP scan did not probe. The selected subnet has no scannable addresses, so ICMP was not sent.",
        ),
        (
            "IP 扫描未执行探活：所选网段没有可扫描地址，本次未拨测 TCP 端口",
            "IP scan did not probe. The selected subnet has no scannable addresses, so TCP ports were not dialed.",
        ),
        (
            "IP 扫描 ICMP 探活失败：探测调用异常，没有地址回报",
            "IP scan ICMP probe failed. The probe call raised an error and no address was reported.",
        ),
        (
            "IP 扫描没有发现在线地址：已发送 ICMP，地址均无应答",
            "IP scan found no online address. ICMP was sent and no address replied.",
        ),
        (
            "IP 扫描没有发现在线地址：已拨测 TCP 端口，地址均无应答",
            "IP scan found no online address. TCP ports were dialed and no address replied.",
        ),
    ],
)
def test_ip_scan_digest_message_overlays_without_dropping_probe_fields(message, english):
    digest = {
        "message": message,
        "scan_method": "icmp",
        "scan_outcome": "no_reply",
        "decision": "ip_scan_no_reply",
    }

    english_digest = overlay_collect_digest_message(digest, "en")
    chinese_digest = overlay_collect_digest_message(digest, "zh-Hans")

    assert english_digest["message"] == english
    assert chinese_digest["message"] == message
    assert english_digest["scan_method"] == "icmp"
    assert english_digest["scan_outcome"] == "no_reply"
    assert english_digest["decision"] == "ip_scan_no_reply"
    assert digest["message"] == message


def test_overlay_collect_digest_message_overlays_system_copy():
    digest = {
        "add": 0,
        "message": "未发现任何有效数据，请检查采集目标连通性、凭据与采集范围配置",
    }

    result = overlay_collect_digest_message(digest, "en")

    assert "No valid data found" in result["message"]
    assert digest["message"].startswith("未发现")
    assert overlay_collect_digest_message({"message": "用户自定义失败"}, "en")["message"] == "用户自定义失败"


def test_overlay_collect_digest_hides_source_traceback():
    digest = {
        "message": '采集任务执行失败（task_id=8）：连接超时 @ File "collector.py", line 12, in run',
        "traceback": 'File "collector.py", line 12, in run\nTimeoutError: 连接超时',
        "decision": "collection_exception",
    }

    presented = present_collect_digest(digest)
    overlaid = overlay_collect_digest_message(digest, "zh-Hans")

    assert presented["message"] == "采集任务执行失败（task_id=8）：连接超时"
    assert "traceback" not in presented
    assert presented["decision"] == "collection_exception"
    assert overlaid["message"] == presented["message"]
    assert "traceback" not in overlaid
    assert "collector.py" not in str(overlaid)
    assert digest["traceback"].startswith("File ")
