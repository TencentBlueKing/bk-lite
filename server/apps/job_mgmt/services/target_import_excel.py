"""作业目标导入的列、示例和填写规则。"""

from apps.core.utils import target_workbook

TARGET_SHEET = target_workbook.TARGET_SHEET
GUIDE_SHEET = target_workbook.GUIDE_SHEET
TEMPLATE_FILENAME = "目标导入模板.xlsx"
MAX_DATA_ROWS = target_workbook.MAX_DATA_ROWS
MAX_FILE_BYTES = target_workbook.MAX_FILE_BYTES
FAILURE_REASON_HEADER = target_workbook.FAILURE_REASON_HEADER

TARGET_HEADERS = (
    "目标编号",
    "目标名称",
    "操作系统",
    "云区域",
    "IP",
    "所属组织",
    "执行驱动",
    "凭据来源",
    "凭据名称",
    "协议",
    "端口",
    "用户名",
    "SSH 凭据类型",
)

_UPDATE_ID = "请填写列表最左列的编号"
_WORKBOOK = target_workbook.TargetWorkbook(
    headers=TARGET_HEADERS,
    widths=(28, 24, 14, 18, 18, 28, 14, 14, 24, 12, 10, 18, 16),
    dropdowns=(
        ("C", '"Linux,Windows"'),
        ("G", '"Ansible"'),
        ("H", '"手动录入,凭据管理"'),
        ("J", '"HTTP,HTTPS"'),
        ("M", '"密码,密钥"'),
    ),
    guide=(
        (32, "先看这里：下方黄色行是填写示例，导入前请删除或改写成你的数据。"),
        (48, "目标编号就是「目标管理」列表最左边那一列的编号。新增：这一格留空。修改：填写列表里已有的那个编号。名称和 IP 不能用来定位要改的目标。"),
        (36, "不要在表里填写密码、私钥、密钥口令。更细的规则见本文件的「填写说明」工作表。"),
    ),
    examples=(
        (
            (None, "示例-新增-linux", "Linux", "填写云区域名称", "192.168.1.10", "填写组织名称", "Ansible", "手动录入", None, None, 22, "root", "密码"),
            "← 新增示例：目标编号留空，导入后由系统生成编号",
        ),
        (
            (_UPDATE_ID, "示例-修改-windows", "Windows", "填写云区域名称", "192.168.1.20", "填写组织名称", "Ansible", "凭据管理", "填写凭据名称", "HTTPS", 5986, None, None),
            "← 修改示例：把左侧改成「目标管理」列表最左列的编号，不要填名称或 IP",
        ),
    ),
    instructions=(
        "目标编号是「目标管理」列表最左边那一列的编号。新增：目标编号留空。修改：填写列表里已有的编号。名称和 IP 都不是更新键。",
        "「目标」表上方是使用说明，黄色行是示例。导入前请删除或改写说明和示例。修改示例里的「请填写列表最左列的编号」是占位说明，必须换成真实编号后才能更新。",
        "不要填写密码、私钥、密钥口令。手动录入的密码或私钥导入后到目标编辑页补齐，补齐前不能用于执行。",
        "请按表头填写，不要改表头，也不要增加列。",
        "常用端口：Linux 22；Windows HTTP 5985、HTTPS 5986。端口必须在「目标」表填写，不会按协议自动补。",
        "所属组织填组织树上的名称，多个名称用英文逗号分隔。",
        "执行驱动只能填 Ansible。凭据来源只能填「手动录入」或「凭据管理」。",
        "最多 1000 行数据（不含表头、导读和空行），文件不超过 5MB。",
    ),
)


class TargetImportFileError(Exception):
    """整文件拒绝。调用方返回 4xx，不落任何行。"""


def build_target_import_template() -> bytes:
    return _WORKBOOK.build_template()


def build_target_import_failures(failed_rows: list[dict]) -> bytes:
    return _WORKBOOK.build_failures(failed_rows)


def load_target_import_rows(content: bytes) -> list[tuple[int, list[str]]]:
    return _WORKBOOK.load_rows(content, TargetImportFileError)
