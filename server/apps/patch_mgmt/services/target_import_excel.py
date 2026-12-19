"""补丁目标 Excel 模板与解析。只服务 patch_mgmt。"""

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
_HEADER_ERROR = "导入文件表头不正确：必须与模板的 10 列完全一致，不能缺少列，也不能包含未知列"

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

_DROPDOWNS = {
    "C": '"Linux,Windows"',
    "H": '"HTTP,HTTPS"',
    "J": '"密码,密钥"',
}

_EXAMPLE_FILL = "FFF8E1"
_GUIDE_FILL = "F0F5FA"
_HEADER_FILL = "1F4E79"
_HEADER_ROW = 4
_FIRST_DATA_ROW = _HEADER_ROW + 1
_LAST_DATA_ROW = _HEADER_ROW + MAX_DATA_ROWS
_GUIDE_ROW_HEIGHTS = (32, 48, 48)
_UPDATE_EXAMPLE_ROW_HEIGHT = 32
_NOTE_COLUMN_WIDTH = 64
_UPDATE_EXAMPLE_ID = "请填写列表最左列的编号"
_ID_PROMPT_TITLE = "目标编号"
_ID_PROMPT = "可以留空。留空时，同一组织下的名称或相同 IP 对上已有目标就更新，都对不上才新增。填写编号则改列表里的那一条。"
_EXAMPLE_ROWS = (
    (None, "示例-新增-linux", "Linux", "填写云区域名称", "192.168.1.10", "填写组织名称", 22, None, "root", "密码"),
    (_UPDATE_EXAMPLE_ID, "示例-修改-windows", "Windows", "填写云区域名称", "192.168.1.20", "填写组织名称", 5986, "HTTPS", "Administrator", None),
)
_EXAMPLE_NOTES = (
    "← 新增示例：名称和 IP 都对不上已有目标时才会新增。Linux 使用 SSH，协议留空",
    "← 修改示例：名称或 IP 与已有目标相同就会更新；也可以把左侧改成列表编号。Windows 使用 WinRM，SSH 凭据类型留空",
)
_SHEET_GUIDE = (
    "先看这里：下方黄色行是填写示例，导入前请删除或改写成你的数据。",
    "目标编号可以留空。留空时，同一组织下的名称或相同 IP 对上已有目标就更新，都对不上才新增。填写编号则改列表里的那一条。",
    "不要在表里填写密码、私钥、密钥口令。Linux 填写 SSH 端口、用户名和 SSH 凭据类型，协议留空；Windows 填写 WinRM 端口、协议和用户名，SSH 凭据类型留空。",
)
_INSTRUCTION_LINES = (
    "目标编号可以留空。留空时，同一组织下的名称或相同 IP 对上已有目标就更新，都对不上才新增。填写编号则改列表里的那一条。",
    "「目标」表上方是使用说明，黄色行是示例。导入前请删除或改写说明和示例。修改示例里的「请填写列表最左列的编号」是占位说明，必须换成真实编号后才能更新。",
    "不要填写密码、私钥、密钥口令。手动录入的密码或私钥导入后到目标编辑页补齐，补齐前不能用于执行。",
    "请按表头填写，不要改表头，也不要增加列。",
    "Linux 使用 SSH：端口常用 22，协议必须留空，SSH 凭据类型填「密码」或「密钥」。Windows 使用 WinRM：协议填 HTTP 或 HTTPS，端口常用 HTTP 5985、HTTPS 5986，SSH 凭据类型必须留空。端口必须在「目标」表填写。",
    "所属组织填组织树上的名称，多个名称用英文逗号分隔。",
    "节点管理同步来源的目标不能通过导入改写基本信息，对应行会失败，其他行仍会导入。",
    "最多 1000 行数据（不含表头、导读和空行），文件不超过 5MB。格式或取值校验不通过时整批不写入。权限不足、找不到编号或节点来源不能改写时，只记该行。",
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
    widths = (28, 24, 14, 18, 18, 28, 10, 12, 18, 16)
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
    """失败明细：原行 10 列加上失败原因，便于改完再导。"""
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

    在前 10 行内定位与模板一致的 10 列表头，且该行右侧不能再有内容。只解析表头以下的行。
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
