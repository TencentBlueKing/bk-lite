"""目标导入工作簿的版式和读写。各业务模块提供列和填写规则，独立处理校验、权限及写入。"""

from contextlib import closing
from dataclasses import dataclass
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

TARGET_SHEET = "目标"
GUIDE_SHEET = "填写说明"
FAILURE_REASON_HEADER = "失败原因"
MAX_DATA_ROWS = 1000
MAX_FILE_BYTES = 5 * 1024 * 1024
_HEADER_SCAN_ROWS = 10
_HEADER_ROW = 4
_FIRST_DATA_ROW = _HEADER_ROW + 1
_LAST_DATA_ROW = _HEADER_ROW + MAX_DATA_ROWS


def read_target_upload(upload, error: type[Exception]) -> bytes:
    if upload is None:
        raise error("请上传 xlsx 文件")
    filename = str(getattr(upload, "name", "") or "")
    if not filename.lower().endswith(".xlsx"):
        raise error("仅支持 .xlsx 文件")
    size = getattr(upload, "size", None)
    if isinstance(size, int) and size > MAX_FILE_BYTES:
        raise error("文件超过 5MB 上限，未导入任何数据")
    return upload.read()


def _save(workbook: Workbook) -> bytes:
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _header_cells(row) -> tuple[str, ...]:
    cells = [_cell_text(value) for value in row]
    while cells and not cells[-1]:
        cells.pop()
    return tuple(cells)


@dataclass(frozen=True)
class TargetWorkbook:
    headers: tuple[str, ...]
    widths: tuple[int, ...]
    dropdowns: tuple[tuple[str, str], ...]
    guide: tuple[tuple[int, str], ...]
    examples: tuple[tuple[tuple[str | int | None, ...], str], ...]
    instructions: tuple[str, ...]

    def build_template(self) -> bytes:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = TARGET_SHEET
        self._write_guide(sheet)
        self._write_header(sheet)
        self._write_examples(sheet)
        self._write_validations(sheet)
        sheet.freeze_panes = f"A{_FIRST_DATA_ROW}"
        sheet.auto_filter.ref = f"A{_HEADER_ROW}:{get_column_letter(len(self.headers))}{_HEADER_ROW}"

        guide = workbook.create_sheet(GUIDE_SHEET)
        guide["A1"] = GUIDE_SHEET
        guide["A1"].font = Font(bold=True, size=14)
        for offset, line in enumerate(self.instructions, start=2):
            guide[f"A{offset}"] = line
        guide.column_dimensions["A"].width = 88
        return _save(workbook)

    def _write_guide(self, sheet) -> None:
        fill = PatternFill("solid", fgColor="F0F5FA")
        alignment = Alignment(wrap_text=True, vertical="center")
        for index, (height, text) in enumerate(self.guide, start=1):
            sheet.merge_cells(start_row=index, start_column=1, end_row=index, end_column=len(self.headers))
            for column in range(1, len(self.headers) + 1):
                cell = sheet.cell(index, column)
                cell.fill = fill
                cell.alignment = alignment
            sheet.cell(index, 1, text).font = Font(bold=index == 1)
            sheet.row_dimensions[index].height = height

    def _write_header(self, sheet) -> None:
        fill = PatternFill("solid", fgColor="1F4E79")
        font = Font(color="FFFFFF", bold=True)
        alignment = Alignment(horizontal="center", vertical="center")
        for column, (value, width) in enumerate(zip(self.headers, self.widths, strict=True), start=1):
            cell = sheet.cell(_HEADER_ROW, column, value)
            cell.fill = fill
            cell.font = font
            cell.alignment = alignment
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.row_dimensions[_HEADER_ROW].height = 22

    def _write_examples(self, sheet) -> None:
        fill = PatternFill("solid", fgColor="FFF8E1")
        note_font = Font(italic=True, color="5B6770")
        alignment = Alignment(wrap_text=True, vertical="center")
        note_column = len(self.headers) + 1
        sheet.column_dimensions[get_column_letter(note_column)].width = 64
        for row, (example, text) in enumerate(self.examples, start=_FIRST_DATA_ROW):
            for column, value in enumerate(example, start=1):
                sheet.cell(row, column, value).fill = fill
            note = sheet.cell(row, note_column, text)
            note.font = note_font
            note.alignment = alignment
        sheet.cell(_FIRST_DATA_ROW + 1, 1).alignment = alignment
        sheet.row_dimensions[_FIRST_DATA_ROW + 1].height = 32

    def _write_validations(self, sheet) -> None:
        for column, formula in self.dropdowns:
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
            promptTitle="目标编号",
            prompt="这是「目标管理」列表最左边那一列的编号。新增请留空；修改请填写列表里已有的编号。不要填名称或 IP。",
        )
        prompt.add(f"A{_FIRST_DATA_ROW}:A{_LAST_DATA_ROW}")
        sheet.add_data_validation(prompt)

    def build_failures(self, failed_rows: list[dict]) -> bytes:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = TARGET_SHEET
        sheet.append([*self.headers, FAILURE_REASON_HEADER])
        width = len(self.headers)
        for item in failed_rows:
            values = list(item.get("values") or [])
            values = (values + [""] * width)[:width]
            sheet.append([*values, item.get("reason") or ""])
        return _save(workbook)

    def load_rows(self, content: bytes, error: type[Exception]) -> list[tuple[int, list[str]]]:
        """兼容首表旧模板。表头必须完整匹配，数据行只读模板列，保留原行号。"""
        if not content:
            raise error("无法解析 Excel 文件")
        if len(content) > MAX_FILE_BYTES:
            raise error("文件超过 5MB 上限，未导入任何数据")
        try:
            workbook = load_workbook(BytesIO(content), read_only=True, data_only=False)
        except Exception as exc:
            raise error("无法解析 Excel 文件") from exc
        with closing(workbook):
            if not workbook.sheetnames:
                raise error("无法解析 Excel 文件")
            sheet = workbook[TARGET_SHEET] if TARGET_SHEET in workbook.sheetnames else workbook.worksheets[0]
            rows = enumerate(sheet.iter_rows(values_only=True), start=1)
            width = len(self.headers)
            for number, raw in rows:
                if number > _HEADER_SCAN_ROWS:
                    break
                if raw and _header_cells(raw) == self.headers:
                    return _read_data(rows, width, error)
            raise error(f"导入文件表头不正确：必须与模板的 {width} 列完全一致，不能缺少列，也不能包含未知列")


def _read_data(rows, width: int, error: type[Exception]) -> list[tuple[int, list[str]]]:
    parsed = []
    for number, raw in rows:
        values = [_cell_text(value) for value in raw[:width]]
        if not any(values):
            continue
        values.extend([""] * (width - len(values)))
        parsed.append((number, values))
        if len(parsed) > MAX_DATA_ROWS:
            raise error("数据行超过 1000 行上限，未导入任何数据")
    return parsed
