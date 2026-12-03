"""资产 Excel 模板的表头行约定。导入模板和实例导出共用。"""

FIELD_DESCRIPTION_HEADER = "字段说明(请勿编辑)"
LEGACY_DATA_START_ROW = 4
DESCRIBED_DATA_START_ROW = 5


def data_start_row(fourth_row_label) -> int:
    """第四行第一列是字段说明时，实例数据从第五行开始；旧模板仍从第四行开始。"""
    if fourth_row_label == FIELD_DESCRIPTION_HEADER:
        return DESCRIBED_DATA_START_ROW
    return LEGACY_DATA_START_ROW


def field_note(user_prompt) -> str | None:
    """用户提示写入说明行。只含空白时留空，其余保留原文。"""
    if user_prompt is None:
        return None
    text = str(user_prompt)
    if not text.strip():
        return None
    return text
