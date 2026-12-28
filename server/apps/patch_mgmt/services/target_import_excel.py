"""补丁目标导入的列、示例和填写规则。"""

from apps.core.utils import target_workbook

TARGET_SHEET = target_workbook.TARGET_SHEET
GUIDE_SHEET = target_workbook.GUIDE_SHEET
TEMPLATE_FILENAME = "目标导入模板.xlsx"
MAX_DATA_ROWS = target_workbook.MAX_DATA_ROWS
MAX_FILE_BYTES = target_workbook.MAX_FILE_BYTES
FAILURE_REASON_HEADER = target_workbook.FAILURE_REASON_HEADER

COL_ID = "目标编号"
COL_NAME = "目标名称"
COL_OS = "操作系统"
COL_REGION = "云区域"
COL_IP = "IP"
COL_ORG = "所属组织"
COL_PORT = "端口"
COL_SCHEME = "协议"
COL_USER = "用户名"
COL_SSH_TYPE = "SSH 凭据类型"

TARGET_HEADERS = (
    COL_ID,
    COL_NAME,
    COL_OS,
    COL_REGION,
    COL_IP,
    COL_ORG,
    COL_PORT,
    COL_SCHEME,
    COL_USER,
    COL_SSH_TYPE,
)

_UPDATE_ID = "请填写列表最左列的编号"
_WORKBOOK = target_workbook.TargetWorkbook(
    headers=TARGET_HEADERS,
    widths=(28, 24, 14, 18, 18, 28, 10, 12, 18, 16),
    dropdowns=(
        ("C", '"Linux,Windows"'),
        ("H", '"HTTP,HTTPS"'),
        ("J", '"密码,密钥"'),
    ),
    guide=(
        (32, "先看这里：下方黄色行是填写示例，导入前请删除或改写成你的数据。"),
        (48, "目标编号就是「目标管理」列表最左边那一列的编号。新增：这一格留空。修改：填写列表里已有的那个编号。名称和 IP 不能用来定位要改的目标。"),
        (48, "不要在表里填写密码、私钥、密钥口令。Linux 填写 SSH 端口、用户名和 SSH 凭据类型，协议留空；Windows 填写 WinRM 端口、协议和用户名，SSH 凭据类型留空。"),
    ),
    examples=(
        (
            (None, "示例-新增-linux", "Linux", "填写云区域名称", "192.168.1.10", "填写组织名称", 22, None, "root", "密码"),
            "← 新增示例：目标编号留空。Linux 使用 SSH，协议留空",
        ),
        (
            (_UPDATE_ID, "示例-修改-windows", "Windows", "填写云区域名称", "192.168.1.20", "填写组织名称", 5986, "HTTPS", "Administrator", None),
            "← 修改示例：把左侧改成「目标管理」列表最左列的编号。Windows 使用 WinRM，SSH 凭据类型留空",
        ),
    ),
    instructions=(
        "目标编号是「目标管理」列表最左边那一列的编号。新增：目标编号留空。修改：填写列表里已有的编号。名称和 IP 都不是更新键。",
        "「目标」表上方是使用说明，黄色行是示例。导入前请删除或改写说明和示例。修改示例里的「请填写列表最左列的编号」是占位说明，必须换成真实编号后才能更新。",
        "不要填写密码、私钥、密钥口令。手动录入的密码或私钥导入后到目标编辑页补齐，补齐前不能用于执行。",
        "请按表头填写，不要改表头，也不要增加列。",
        "Linux 使用 SSH：端口常用 22，协议必须留空，SSH 凭据类型填「密码」或「密钥」。Windows 使用 WinRM：协议填 HTTP 或 HTTPS，端口常用 HTTP 5985、HTTPS 5986，SSH 凭据类型必须留空。端口必须在「目标」表填写。",
        "所属组织填组织树上的名称，多个名称用英文逗号分隔。",
        "节点管理同步来源的目标不能通过导入改写基本信息，对应行会失败，其他行仍会导入。",
        "最多 1000 行数据（不含表头、导读和空行），文件不超过 5MB。某一行校验或写入失败只记该行原因，不影响其他成功行。",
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
