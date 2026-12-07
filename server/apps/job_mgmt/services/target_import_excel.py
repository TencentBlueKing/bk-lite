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
_HEADER_SCAN_ROWS = 10
_HEADER_ERROR = "导入文件表头不正确：必须与模板的 13 列完全一致，不能缺少列，也不能包含未知列"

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
_GUIDE_FILL = "F0F5FA"
_HEADER_FILL = "1F4E79"
_HEADER_ROW = 4
_FIRST_DATA_ROW = _HEADER_ROW + 1
_LAST_DATA_ROW = _HEADER_ROW + MAX_DATA_ROWS
_GUIDE_ROW_HEIGHTS = (32, 48, 36)
_UPDATE_EXAMPLE_ROW_HEIGHT = 32
_NOTE_COLUMN_WIDTH = 64
_UPDATE_EXAMPLE_ID = "请填写列表最左列的编号"
_ID_PROMPT_TITLE = "目标编号"
_ID_PROMPT = "这是「目标管理」列表最左边那一列的编号。新增请留空；修改请填写列表里已有的编号。不要填名称或 IP。"
_EXAMPLE_ROWS = (
    (None, "示例-新增-linux", "Linux", "填写云区域名称", "192.168.1.10", "填写组织名称", "Ansible", "手动录入", None, None, 22, "root", "密码"),
    (_UPDATE_EXAMPLE_ID, "示例-修改-windows", "Windows", "填写云区域名称", "192.168.1.20", "填写组织名称", "Ansible", "凭据管理", "填写凭据名称", "HTTPS", 5986, None, None),
)
_EXAMPLE_NOTES = (
    "← 新增示例：目标编号留空，导入后由系统生成编号",
    "← 修改示例：把左侧改成「目标管理」列表最左列的编号，不要填名称或 IP",
)
_SHEET_GUIDE = (
    "先看这里：下方黄色行是填写示例，导入前请删除或改写成你的数据。",
    "目标编号就是「目标管理」列表最左边那一列的编号。新增：这一格留空。修改：填写列表里已有的那个编号。名称和 IP 不能用来定位要改的目标。",
    "不要在表里填写密码、私钥、密钥口令。更细的规则见本文件的「填写说明」工作表。",
)
_INSTRUCTION_LINES = (
    "目标编号是「目标管理」列表最左边那一列的编号。新增：目标编号留空。修改：填写列表里已有的编号。名称和 IP 都不是更新键。",
    "「目标」表上方是使用说明，黄色行是示例。导入前请删除或改写说明和示例。修改示例里的「请填写列表最左列的编号」是占位说明，必须换成真实编号后才能更新。",
    "不要填写密码、私钥、密钥口令。手动录入的密码或私钥导入后到目标编辑页补齐，补齐前不能用于执行。",
    "请按表头填写，不要改表头，也不要增加列。",
    "常用端口：Linux 22；Windows HTTP 5985、HTTPS 5986。端口必须在「目标」表填写，不会按协议自动补。",
    "所属组织填组织树上的名称，多个名称用英文逗号分隔。",
    "执行驱动只能填 Ansible。凭据来源只能填「手动录入」或「凭据管理」。",
    "最多 1000 行数据（不含表头、导读和空行），文件不超过 5MB。",
)


class TargetImportFileError(Exception):
    """整文件拒绝。调用方返回 4xx，不落任何行。"""


def _write_sheet_guide(sheet) -> None:
    fill = PatternFill("solid", fgColor=_GUIDE_FILL)
    last_column = len(TARGET_HEADERS)
    for row_index, text in enumerate(_SHEET_GUIDE, start=1):
        sheet.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=last_column)
        for column in range(1, last_column + 1):
            cell = sheet.cell(row_index, column)
            cell.fill = fill
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        cell = sheet.cell(row_index, 1, text)
        cell.font = Font(bold=row_index == 1)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.row_dimensions[row_index].height = _GUIDE_ROW_HEIGHTS[row_index - 1]


def _write_header(sheet) -> None:
    header_fill = PatternFill("solid", fgColor=_HEADER_FILL)
    header_font = Font(color="FFFFFF", bold=True)
    header_alignment = Alignment(horizontal="center", vertical="center")
    for column, value in enumerate(TARGET_HEADERS, start=1):
        cell = sheet.cell(_HEADER_ROW, column, value)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_alignment
    sheet.row_dimensions[_HEADER_ROW].height = 22


def _write_examples(sheet) -> None:
    example_fill = PatternFill("solid", fgColor=_EXAMPLE_FILL)
    note_font = Font(italic=True, color="5B6770")
    note_alignment = Alignment(wrap_text=True, vertical="center")
    for offset, example in enumerate(_EXAMPLE_ROWS):
        row_number = _FIRST_DATA_ROW + offset
        for column, value in enumerate(example, start=1):
            cell = sheet.cell(row_number, column, value)
            cell.fill = example_fill
        note = sheet.cell(row_number, len(TARGET_HEADERS) + 1, _EXAMPLE_NOTES[offset])
        note.font = note_font
        note.alignment = note_alignment
    update_number = sheet.cell(_FIRST_DATA_ROW + 1, 1)
    update_number.alignment = Alignment(wrap_text=True, vertical="center")
    sheet.row_dimensions[_FIRST_DATA_ROW + 1].height = _UPDATE_EXAMPLE_ROW_HEIGHT


def _write_validations(sheet) -> None:
    for column, formula in _DROPDOWNS.items():
        validation = DataValidation(type="list", formula1=formula, allow_blank=True)
        validation.error = "请从下拉列表中选择"
        validation.errorTitle = "取值无效"
        validation.add(f"{column}{_FIRST_DATA_ROW}:{column}{_LAST_DATA_ROW}")
        sheet.add_data_validation(validation)
    prompt = DataValidation(
        type="custom",
        formula1="TRUE",
        allow_blank=True,
        showErrorMessage=False,
        showInputMessage=True,
        promptTitle=_ID_PROMPT_TITLE,
        prompt=_ID_PROMPT,
    )
    prompt.add(f"A{_FIRST_DATA_ROW}:A{_LAST_DATA_ROW}")
    sheet.add_data_validation(prompt)


def _write_instruction_sheet(workbook) -> None:
    guide = workbook.create_sheet(GUIDE_SHEET)
    guide["A1"] = "填写说明"
    guide["A1"].font = Font(bold=True, size=14)
    for offset, line in enumerate(_INSTRUCTION_LINES, start=2):
        guide[f"A{offset}"] = line
    guide.column_dimensions["A"].width = 88


def build_target_import_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = TARGET_SHEET
    _write_sheet_guide(sheet)
    _write_header(sheet)
    widths = (28, 24, 14, 18, 18, 28, 14, 14, 24, 12, 10, 18, 16)
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.column_dimensions[get_column_letter(len(TARGET_HEADERS) + 1)].width = _NOTE_COLUMN_WIDTH
    _write_examples(sheet)
    _write_validations(sheet)
    sheet.freeze_panes = f"A{_FIRST_DATA_ROW}"
    sheet.auto_filter.ref = f"A{_HEADER_ROW}:{get_column_letter(len(TARGET_HEADERS))}{_HEADER_ROW}"
    _write_instruction_sheet(workbook)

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
    """解析「目标」工作表。

    在前 10 行内定位与模板一致的 13 列表头，且该行右侧不能再有内容。只解析表头以下的行。
    表头、体积和行数错误整文件拒绝。
    """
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
        header_row_number = None
        for row_number, raw in enumerate(rows, start=1):
            if row_number > _HEADER_SCAN_ROWS:
                break
            if raw and _header_cells(raw) == list(TARGET_HEADERS):
                header_row_number = row_number
                break
        if header_row_number is None:
            raise TargetImportFileError(_HEADER_ERROR)
        parsed = []
        for row_number, raw in enumerate(rows, start=header_row_number + 1):
            values = [_cell_text(raw[index] if raw and index < len(raw) else None) for index in range(len(TARGET_HEADERS))]
            if not any(values):
                continue
            parsed.append((row_number, values))
            if len(parsed) > MAX_DATA_ROWS:
                raise TargetImportFileError("数据行超过 1000 行上限，未导入任何数据")
        return parsed
    finally:
        workbook.close()
