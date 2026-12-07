"""作业目标 Excel 模板与解析。只服务 job_mgmt，不调用其他模块的导入导出。"""

from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

TARGET_SHEET = "目标"
GUIDE_SHEET = "填写说明"
TEMPLATE_FILENAME = "目标导入模板.xlsx"
MAX_DATA_ROWS = 1000
MAX_FILE_BYTES = 5 * 1024 * 1024
FAILURE_REASON_HEADER = "失败原因"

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

_DROPDOWNS = {
    "C": '"Linux,Windows"',
    "G": '"Ansible"',
    "H": '"手动录入,凭据管理"',
    "J": '"HTTP,HTTPS"',
    "M": '"密码,密钥"',
}

# 占位文案不是合法业务值。未改直接导入时，新增行对不上云区域/组织，修改行编号不是正整数。
_EXAMPLE_FILL = "FFF8E1"
_EXAMPLE_ROWS = (
    (None, "示例-新增-linux", "Linux", "填写云区域名称", "192.168.1.10", "填写组织名称", "Ansible", "手动录入", None, None, 22, "root", "密码"),
    ("填写已有编号", "示例-修改-windows", "Windows", "填写云区域名称", "192.168.1.20", "填写组织名称", "Ansible", "凭据管理", "填写凭据名称", "HTTPS", 5986, None, None),
)


class TargetImportFileError(Exception):
    """整文件拒绝。调用方返回 4xx，不落任何行。"""


def build_target_import_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = TARGET_SHEET
    sheet.append(list(TARGET_HEADERS))
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 22
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(TARGET_HEADERS))}1"
    widths = (14, 24, 14, 18, 18, 28, 14, 14, 24, 12, 10, 18, 16)
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for column, formula in _DROPDOWNS.items():
        validation = DataValidation(type="list", formula1=formula, allow_blank=True)
        validation.error = "请从下拉列表中选择"
        validation.errorTitle = "取值无效"
        validation.add(f"{column}2:{column}{MAX_DATA_ROWS + 1}")
        sheet.add_data_validation(validation)
    example_fill = PatternFill("solid", fgColor=_EXAMPLE_FILL)
    for example in _EXAMPLE_ROWS:
        sheet.append(list(example))
    for row in sheet.iter_rows(min_row=2, max_row=1 + len(_EXAMPLE_ROWS), max_col=len(TARGET_HEADERS)):
        for cell in row:
            cell.fill = example_fill

    guide = workbook.create_sheet(GUIDE_SHEET)
    guide["A1"] = "填写说明"
    guide["A1"].font = Font(bold=True, size=14)
    lines = (
        "请在「目标」工作表按表头填写，不要改表头，也不要增加列。",
        "目标编号留空表示新增；填写已有目标编号表示按主键更新。名称和 IP 都不是更新键。",
        "不要填写密码、私钥、密钥口令。手动录入的密码或私钥导入后到目标编辑页补齐，补齐前不能用于执行。",
        "常用端口：Linux 22；Windows HTTP 5985、HTTPS 5986。端口必须在「目标」表填写，不会按协议自动补。",
        "所属组织填组织树上的名称，多个名称用英文逗号分隔。",
        "执行驱动只能填 Ansible。凭据来源只能填「手动录入」或「凭据管理」。",
        "最多 1000 行数据（不含表头和空行），文件不超过 5MB。",
        "「目标」表第 2、3 行是填写示例：第 2 行是新增（目标编号留空），第 3 行是修改（把「填写已有编号」换成列表里的目标编号）。",
        "导入前请删除或改写这两行示例。示例里没有密码、私钥、密钥口令，这两项仍要到目标编辑页补。",
    )
    for offset, line in enumerate(lines, start=2):
        guide[f"A{offset}"] = line
    guide.column_dimensions["A"].width = 88

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def build_target_import_failures(failed_rows: list[dict]) -> bytes:
    """失败明细：原行 13 列加上失败原因，便于改完再导。"""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = TARGET_SHEET
    sheet.append([*TARGET_HEADERS, FAILURE_REASON_HEADER])
    for item in failed_rows:
        values = list(item.get("values") or [])
        values = (values + [""] * len(TARGET_HEADERS))[: len(TARGET_HEADERS)]
        sheet.append([*values, item.get("reason") or ""])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).strip()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _header_cells(row) -> list[str]:
    cells = [_cell_text(value) for value in row]
    while cells and cells[-1] == "":
        cells.pop()
    return cells


def load_target_import_rows(content: bytes) -> list[tuple[int, list[str]]]:
    """解析「目标」工作表。表头、体积和行数错误整文件拒绝。"""
    if not content:
        raise TargetImportFileError("无法解析 Excel 文件")
    if len(content) > MAX_FILE_BYTES:
        raise TargetImportFileError("文件超过 5MB 上限，未导入任何数据")
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=False)
    except Exception as exc:
        raise TargetImportFileError("无法解析 Excel 文件") from exc
    try:
        if not workbook.sheetnames:
            raise TargetImportFileError("无法解析 Excel 文件")
        sheet = workbook[TARGET_SHEET] if TARGET_SHEET in workbook.sheetnames else workbook.worksheets[0]
        rows = sheet.iter_rows(values_only=True)
        try:
            header_row = next(rows)
        except StopIteration as exc:
            raise TargetImportFileError("导入文件表头不正确：必须与模板的 13 列完全一致，不能缺少列，也不能包含未知列") from exc
        if _header_cells(header_row) != list(TARGET_HEADERS):
            raise TargetImportFileError("导入文件表头不正确：必须与模板的 13 列完全一致，不能缺少列，也不能包含未知列")
        parsed = []
        for row_number, raw in enumerate(rows, start=2):
            values = [_cell_text(raw[index] if raw and index < len(raw) else None) for index in range(len(TARGET_HEADERS))]
            if not any(values):
                continue
            parsed.append((row_number, values))
            if len(parsed) > MAX_DATA_ROWS:
                raise TargetImportFileError("数据行超过 1000 行上限，未导入任何数据")
        return parsed
    finally:
        workbook.close()
