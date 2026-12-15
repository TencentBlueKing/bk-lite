import json
import re
from io import BytesIO

import openpyxl
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from apps.cmdb.constants.constants import ASSOCIATION_TYPE, ATTR_TYPE_MAP, ENUM, ORGANIZATION, USER
from apps.cmdb.model_ops.extensions import is_file_attr_type
from apps.cmdb.services.model import ModelManage
from apps.cmdb.utils.excel_template import FIELD_DESCRIPTION_HEADER, field_note


def serialize_tag_values_for_export(values: list[str]) -> str:
    if not values:
        return ""
    return ",".join([str(value).strip() for value in values if str(value).strip()])


_INVALID_SHEET_TITLE_CHARS = re.compile(r"[\\*?:/\[\]]")
_MAX_SHEET_TITLE_LENGTH = 31


def _enum_helper_sheet_title(display_name, used_titles) -> str:
    """为枚举辅助表分配合法、唯一且不超过 31 个字符的标题。

    字段展示名可以包含斜杠等 Excel 工作表不允许的字符，不能直接作为标题。
    """
    cleaned = _INVALID_SHEET_TITLE_CHARS.sub("_", str(display_name or "")).strip().strip("'")
    if not cleaned:
        cleaned = "enum"
    used = {str(title).casefold() for title in used_titles}
    base = cleaned[:_MAX_SHEET_TITLE_LENGTH]
    if base.casefold() not in used:
        return base

    number = 2
    while True:
        suffix = f"_{number}"
        candidate = f"{base[: _MAX_SHEET_TITLE_LENGTH - len(suffix)]}{suffix}"
        if candidate.casefold() not in used:
            return candidate
        number += 1


class Export:
    def __init__(self, attrs, model_id: str = "", association: list = None, *, model_name_map=None):
        self.attrs = attrs
        self.model_id = model_id
        self.association = association if association is not None else []
        self.association_type_map = {}
        self.model_name_map = dict(model_name_map or {})
        self.model_asso_id_map = {}
        if self.association:
            self.association_type_map = {i["asst_id"]: i["asst_name"] for i in ASSOCIATION_TYPE}
            if model_name_map is None:
                self.set_model_name_map()
            self.association = [
                item
                for item in self.association
                if self.model_name_map.get(item["src_model_id"] if self.model_id == item["dst_model_id"] else item["dst_model_id"])
            ]

    @staticmethod
    def _format_user_display_username(user_option: dict | None):
        """将用户 option(dict) 格式化为 display_name(username)，返回None表示无法格式化。"""
        if not user_option:
            return None

        username = user_option.get("username") or user_option.get("name")
        display_name = user_option.get("display_name")
        if display_name and username:
            return f"{display_name}({username})"
        return display_name or username

    def set_model_name_map(self):
        models = ModelManage.search_model()
        for model in models:
            self.model_name_map[model["model_id"]] = model["model_name"]

    def set_row_color(self, sheet, row_num, color):
        """行添加颜色"""
        for cell in sheet[row_num]:
            cell.fill = PatternFill(start_color=color, end_color=color, fill_type="solid")

    def set_cell_color(self, sheet, row, col, color):
        """给指定单元格添加颜色"""
        cell = sheet.cell(row=row, column=col)
        cell.fill = PatternFill(start_color=color, end_color=color, fill_type="solid")

    def generate_header(self, *, write_only=False):
        """创建Excel文件, 设置属性与样式"""
        workbook = openpyxl.Workbook(write_only=write_only)
        sheet = workbook.create_sheet() if write_only else workbook.active
        # 设置sheet名称为model_id
        sheet.title = self.model_id
        sheet.sheet_format.defaultColWidth = 20
        sheet.sheet_format.defaultRowHeight = 15
        attrs_name, attrs_type, attrs_id, attrs_note, index = (
            ["字段名(请勿编辑)"],
            ["字段类型(请勿编辑)"],
            ["字段标识(请勿编辑)"],
            [FIELD_DESCRIPTION_HEADER],
            0,
        )

        for attr_info in self.attrs:
            # 过滤掉 _display 冗余字段
            if attr_info.get("is_display_field"):
                continue
            # 附件/图片字段（企业版）不进入 Excel 导入导出
            if is_file_attr_type(attr_info.get("attr_type")):
                continue
            attr_name = f"{attr_info['attr_name']}(必填)" if attr_info.get("is_required") else attr_info["attr_name"]
            attrs_name.append(attr_name)
            attrs_id.append(attr_info["attr_id"])
            attrs_note.append(field_note(attr_info.get("user_prompt")))
            index += 1
            if attr_info["attr_type"] in {ENUM}:
                # 修复：Excel列索引需要+1，因为第一列是"字段名(请勿编辑)"
                col_index = index + 1
                sheet.data_validations.append(
                    self.set_enum_validation_by_sheet_data(workbook, attr_info["attr_name"], attr_info["option"], col_index)
                )
            attrs_type.append(ATTR_TYPE_MAP[attr_info["attr_type"]])

        for association in self.association:
            asst_id = association["asst_id"]
            dst_model_id = association["dst_model_id"]
            src_model_id = association["src_model_id"]
            model_asst_id = association["model_asst_id"]
            related_model_id = src_model_id if self.model_id == dst_model_id else dst_model_id
            _asst_model = self.model_name_map.get(related_model_id)
            if not _asst_model:
                continue
            asso_name = f"关联-{self.association_type_map[asst_id]}-{_asst_model}"
            attrs_name.append(asso_name)
            attrs_type.append("关联")
            attrs_id.append(model_asst_id)
            attrs_note.append(None)
            self.model_asso_id_map[model_asst_id] = {_asst_model: model_asst_id}

        note_alignment = Alignment(wrap_text=True, vertical="center")
        if write_only:
            for values, color, wrap in (
                (attrs_name, "92D050", False),
                (attrs_type, "C6EFCE", False),
                (attrs_id, "C6EFCE", False),
                (attrs_note, "C6EFCE", True),
            ):
                cells = []
                for column, value in enumerate(values):
                    cell = self._literal_cell(sheet, value)
                    fill_color = color if column else "FFA500"
                    cell.fill = PatternFill(start_color=fill_color, end_color=fill_color, fill_type="solid")
                    if wrap:
                        cell.alignment = note_alignment
                    cells.append(cell)
                sheet.append(cells)
            sheet.row_dimensions[4].height = 32
            return workbook

        for values in (attrs_name, attrs_type, attrs_id, attrs_note):
            sheet.append(values)
            self._mark_text_cells(sheet)
        self.set_row_color(sheet, 1, "92D050")
        self.set_row_color(sheet, 2, "C6EFCE")
        self.set_row_color(sheet, 3, "C6EFCE")
        self.set_row_color(sheet, 4, "C6EFCE")
        # 给表头四行的第一列添加橘黄色
        self.set_cell_color(sheet, 1, 1, "FFA500")  # A1
        self.set_cell_color(sheet, 2, 1, "FFA500")  # A2
        self.set_cell_color(sheet, 3, 1, "FFA500")  # A3
        self.set_cell_color(sheet, 4, 1, "FFA500")  # A4
        for cell in sheet[4]:
            cell.alignment = note_alignment
        sheet.row_dimensions[4].height = 32

        return workbook

    def return_bytesio(self, workbook):
        """返回一个文件流"""
        file_stream = BytesIO()
        workbook.save(file_stream)
        file_stream.seek(0)
        return file_stream

    def set_enum_validation_by_sheet_data(self, workbook, filed_name, option, index):
        """设置枚举值, 通过sheet数据, 单选"""
        value_list = [i["name"] for i in option]

        # 辅助表标题独立于展示名，避免斜杠等字符或超长名称让模板和导出失败。
        sheet_title = _enum_helper_sheet_title(filed_name, workbook.sheetnames)
        filed_sheet = workbook.create_sheet(title=sheet_title)
        for value in value_list:
            filed_sheet.append([value])

        # 创建 DataValidation 对象；公式必须引用实际生成的工作表名。
        col = get_column_letter(index)
        last_row = max(1, len(value_list))
        quoted_title = filed_sheet.title.replace("'", "''")
        dv = DataValidation(type="list", formula1=f"='{quoted_title}'!$A$1:$A{last_row}")
        dv.sqref = f"{col}5:{col}999"

        return dv

    def export_template(self):
        """导出模板"""
        workbook = self.generate_header()
        return self.return_bytesio(workbook)

    def export_inst_list(self, inst_list, *, association_values=None):
        """导出实例列表"""
        workbook = self.generate_header(write_only=True)
        try:
            self.append_inst_list(workbook, inst_list, association_values=association_values)
            return self.return_bytesio(workbook)
        finally:
            self.close_workbook(workbook)

    @staticmethod
    def close_workbook(workbook):
        """中途查询/写入失败也清理 openpyxl 的临时 XML 文件。"""
        if workbook.write_only:
            for sheet in workbook.worksheets:
                if not sheet.closed:
                    sheet.close()
                if sheet._writer is not None:
                    try:
                        sheet._writer.cleanup()
                    except FileNotFoundError:
                        pass  # 成功保存时 openpyxl 已清理。
        workbook.close()

    def append_inst_list(self, workbook, inst_list, *, association_values=None):
        """写入一批已准备的数据；写行过程不查询图库。"""
        # 找出枚举属性(过滤掉 _display 字段)
        enum_field_dict = {
            attr_info["attr_id"]: {i["id"]: i["name"] for i in attr_info["option"]}
            for attr_info in self.attrs
            if attr_info["attr_type"] in {ORGANIZATION, USER, ENUM} and not attr_info.get("is_display_field")
        }
        user_option_dict = {
            attr_info["attr_id"]: {i.get("id"): i for i in attr_info.get("option", [])}
            for attr_info in self.attrs
            if attr_info["attr_type"] == USER and not attr_info.get("is_display_field")
        }
        for inst_info in inst_list:
            sheet_data = [""]
            for attr in self.attrs:
                # 过滤掉 _display 冗余字段
                if attr.get("is_display_field"):
                    continue
                if is_file_attr_type(attr.get("attr_type")):
                    continue
                if attr["attr_type"] in {ORGANIZATION, USER}:
                    attr_id_value = inst_info.get(attr["attr_id"], "")
                    mapping = enum_field_dict.get(attr["attr_id"], {})
                    # 空值和无法解析的 id 留空。不能写成字符串 None，也不能回写成数字 id。
                    if attr["attr_type"] == USER and attr.get("attr_id") == "operator":
                        values = attr_id_value if isinstance(attr_id_value, list) else [attr_id_value]
                        formatted = []
                        for uid in values:
                            if uid in (None, ""):
                                continue
                            text = self._format_user_display_username(user_option_dict.get(attr["attr_id"], {}).get(uid))
                            if not text:
                                mapped = mapping.get(uid)
                                text = "" if mapped in (None, "") else str(mapped)
                            if text:
                                formatted.append(text)
                        sheet_data.append(",".join(formatted))
                        continue

                    values = attr_id_value if isinstance(attr_id_value, list) else [attr_id_value]
                    names = []
                    for item in values:
                        if item in (None, ""):
                            continue
                        mapped = mapping.get(item)
                        if mapped not in (None, ""):
                            names.append(str(mapped))
                    sheet_data.append(",".join(names))
                    continue

                if attr["attr_type"] == "tag":
                    tag_values = inst_info.get(attr["attr_id"], [])
                    if isinstance(tag_values, list):
                        sheet_data.append(serialize_tag_values_for_export(tag_values))
                    elif isinstance(tag_values, str):
                        sheet_data.append(tag_values)
                    else:
                        sheet_data.append("")
                    continue

                _value = inst_info.get(attr["attr_id"])
                if attr["attr_type"] == ENUM:
                    enum_names = enum_field_dict[attr["attr_id"]]
                    if isinstance(_value, list):
                        names = [str(enum_names[v]) for v in _value if v is not None and enum_names.get(v) not in (None, "")]
                        _value = ",".join(names)
                    else:
                        mapped = enum_names.get(_value)
                        _value = "" if mapped in (None, "") else mapped
                elif attr["attr_type"] == "table":
                    # table字段导出为单列JSON字符串
                    if _value:
                        if isinstance(_value, str):
                            # 已经是JSON字符串,直接使用
                            pass
                        else:
                            # 如果是列表/字典,序列化为JSON
                            _value = json.dumps(_value, ensure_ascii=False)
                    else:
                        _value = ""
                elif attr["attr_type"] == "str":
                    # 字段改回字符串后，历史枚举值仍可能是列表。单元格只接受文本。
                    _value = Export._string_cell_value(_value)
                sheet_data.append(_value)
            self.format_inst_asst_name(inst_info, sheet_data, association_values)
            if workbook.write_only:
                workbook.active.append(self._literal_cell(workbook.active, value) for value in sheet_data)
            else:
                workbook.active.append(sheet_data)

    @staticmethod
    def _string_cell_value(value):
        """字符串字段写入前收成文本。单元素列表取出原值，多元素用逗号拼接。"""
        if isinstance(value, (list, tuple)):
            parts = []
            for item in value:
                if item in (None, ""):
                    continue
                parts.append(item if isinstance(item, str) else str(item))
            return ",".join(parts)
        if value is None or isinstance(value, str):
            return value
        return str(value)

    @staticmethod
    def _mark_text_cells(sheet):
        """普通工作簿的 append 会把以 = 开头的文本写成公式。表头说明按原文保存。"""
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"

    @staticmethod
    def _literal_cell(sheet, value):
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = "s"
        return cell

    def format_inst_asst_name(self, inst_info, sheet_data, association_values=None):
        model_asst_name_map = (association_values or {}).get(inst_info.get("inst_uuid"), {})
        for association in self.association:
            model_asst_id = association["model_asst_id"]
            sheet_data.append(",".join(model_asst_name_map.get(model_asst_id, [])))
