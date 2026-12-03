"""CMDB Export 工具纯逻辑覆盖测试（无 DB；Export 不传 association 时不调图库）。

对照 specs/capabilities/legacy-prd-cmdb-资产.md：Tag 序列化、用户显示名格式化、Excel 模板表头/枚举校验/导出
inst_list 与模板生成。
"""

import openpyxl

from apps.cmdb.utils.export import Export, serialize_tag_values_for_export

# --------------------------------------------------------------------------
# serialize_tag_values_for_export
# --------------------------------------------------------------------------


def test_serialize_tag_values_empty():
    assert serialize_tag_values_for_export([]) == ""
    assert serialize_tag_values_for_export(None) == ""


def test_serialize_tag_values_filters_blank():
    assert serialize_tag_values_for_export(["env:prod", "  ", "app:web"]) == "env:prod,app:web"


def test_serialize_tag_values_strips():
    assert serialize_tag_values_for_export([" a:1 "]) == "a:1"


# --------------------------------------------------------------------------
# _format_user_display_username
# --------------------------------------------------------------------------


def test_format_user_display_none():
    assert Export._format_user_display_username(None) is None
    assert Export._format_user_display_username({}) is None


def test_format_user_display_full():
    out = Export._format_user_display_username({"username": "alice", "display_name": "张三"})
    assert out == "张三(alice)"


def test_format_user_display_name_only():
    assert Export._format_user_display_username({"display_name": "张三"}) == "张三"


def test_format_user_display_username_only():
    assert Export._format_user_display_username({"username": "alice"}) == "alice"


def test_format_user_display_name_fallback():
    # name 字段作为 username 后备
    assert Export._format_user_display_username({"name": "alice", "display_name": "张三"}) == "张三(alice)"


# --------------------------------------------------------------------------
# generate_header / export_template / return_bytesio
# --------------------------------------------------------------------------


_ATTRS = [
    {"attr_id": "inst_name", "attr_name": "实例名", "attr_type": "str", "is_required": True},
    {"attr_id": "ip", "attr_name": "IP", "attr_type": "str"},
    {"attr_id": "status", "attr_name": "状态", "attr_type": "enum", "option": [{"id": "1", "name": "运行"}, {"id": "2", "name": "停止"}]},
    {"attr_id": "display_only", "attr_name": "display", "attr_type": "str", "is_display_field": True},
]


def test_header_writes_user_prompt_and_leaves_blank_notes_empty():
    attrs = [
        {"attr_id": "inst_name", "attr_name": "实例名", "attr_type": "str", "is_required": True, "user_prompt": "用于区分不同实例的唯一名称"},
        {"attr_id": "ip", "attr_name": "IP", "attr_type": "str", "user_prompt": "   "},
        {
            "attr_id": "organization",
            "attr_name": "所属组织",
            "attr_type": "organization",
            "user_prompt": "实例所属的组织。\n填写组织全称，不要写简称。",
        },
    ]
    sheet = Export(attrs, model_id="host").generate_header().active
    assert [cell.value for cell in sheet[4]] == [
        "字段说明(请勿编辑)",
        "用于区分不同实例的唯一名称",
        None,
        "实例所属的组织。\n填写组织全称，不要写简称。",
    ]
    assert sheet["A4"].fill.fgColor.rgb == "00FFA500"
    assert sheet["B4"].fill.fgColor.rgb == "00C6EFCE"
    assert sheet["B4"].alignment.wrap_text is True


def test_user_prompt_starting_with_equals_stays_text():
    prompt = "=请按原文填写"
    attrs = [{"attr_id": "inst_name", "attr_name": "实例名", "attr_type": "str", "user_prompt": prompt}]
    sheet = Export(attrs, model_id="host").generate_header().active
    assert sheet["B4"].value == prompt
    assert sheet["B4"].data_type == "s"

    exporter = Export(attrs, model_id="host")
    loaded = openpyxl.load_workbook(exporter.return_bytesio(exporter.generate_header(write_only=True))).active
    assert loaded["B4"].value == prompt
    assert loaded["B4"].data_type == "s"


def test_generate_header_basics():
    wb = Export(_ATTRS, model_id="host").generate_header()
    sheet = wb.active
    assert sheet.title == "host"
    # 第 1/2/3 行：字段名、字段类型、字段标识；display_field 应被过滤
    names = [c.value for c in sheet[1]]
    ids = [c.value for c in sheet[3]]
    assert "实例名(必填)" in names
    assert "IP" in names
    assert "display_only" not in ids


def test_generate_header_enum_creates_validation_sheet():
    wb = Export(_ATTRS, model_id="host").generate_header()
    # 应为 enum 字段额外创建以字段名命名的 sheet
    assert "状态" in wb.sheetnames


def test_export_template_returns_bytesio():
    stream = Export(_ATTRS, model_id="host").export_template()
    data = stream.read()
    assert data[:2] == b"PK"  # xlsx zip 头


def test_hidden_related_model_is_omitted_from_template(monkeypatch):
    monkeypatch.setattr(
        "apps.cmdb.utils.export.ModelManage.search_model",
        lambda: [
            {
                "model_id": "host",
                "model_name": "主机",
            }
        ],
    )
    association = [
        {
            "model_asst_id": "host_run_docker",
            "src_model_id": "host",
            "dst_model_id": "docker",
            "asst_id": "run",
        }
    ]

    workbook = Export(
        _ATTRS,
        model_id="host",
        association=association,
    ).generate_header()

    assert "host_run_docker" not in [cell.value for cell in workbook.active[3]]


# --------------------------------------------------------------------------
# set_row_color / set_cell_color
# --------------------------------------------------------------------------


def test_set_row_and_cell_color():
    obj = Export(_ATTRS, model_id="host")
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.append(["a", "b", "c"])
    obj.set_row_color(sheet, 1, "FF0000")
    obj.set_cell_color(sheet, 1, 1, "00FF00")
    # 单元格应有 fill 属性（具体 PatternFill 已设置）
    fill = sheet.cell(row=1, column=1).fill
    assert fill.fill_type == "solid"


# --------------------------------------------------------------------------
# export_inst_list（无关联，避免触图）
# --------------------------------------------------------------------------


def test_export_inst_list_basic():
    inst_list = [
        {"_id": 1, "inst_name": "h1", "ip": "1.1.1.1", "status": ["1"]},
        {"_id": 2, "inst_name": "h2", "ip": "2.2.2.2"},
    ]
    # 不传 association → format_inst_asst_name 跳过关联查询
    stream = Export(_ATTRS, model_id="host").export_inst_list(inst_list)
    data = stream.read()
    assert data[:2] == b"PK"


def test_export_inst_list_empty():
    stream = Export(_ATTRS, model_id="host").export_inst_list([])
    data = stream.read()
    assert data[:2] == b"PK"


def test_string_field_writes_legacy_enum_list_as_text():
    attrs = [
        {"attr_id": "inst_name", "attr_name": "系统名称", "attr_type": "str"},
        {"attr_id": "system_code", "attr_name": "系统编号", "attr_type": "str"},
    ]
    stream = Export(attrs, model_id="system").export_inst_list(
        [
            {"inst_name": ["sap"], "system_code": "SYS-SAP"},
            {"inst_name": ["a", "", "b"], "system_code": None},
            {"inst_name": "plain", "system_code": 9999},
        ]
    )
    sheet = openpyxl.load_workbook(stream).active
    assert sheet["B5"].value == "sap"
    assert sheet["C5"].value == "SYS-SAP"
    assert sheet["B6"].value == "a,b"
    assert sheet["C6"].value is None
    assert sheet["B7"].value == "plain"
    assert sheet["C7"].value == "9999"


def test_sequential_export_preserves_headers_styles_and_enum_validation():
    exporter = Export(_ATTRS, model_id="host")
    workbook = exporter.generate_header(write_only=True)
    exporter.append_inst_list(workbook, [{"inst_name": "h1", "status": "1"}])
    exporter.append_inst_list(workbook, [{"inst_name": "h2", "status": ["2"]}])
    loaded = openpyxl.load_workbook(exporter.return_bytesio(workbook))
    sheet = loaded.active
    assert sheet.title == "host"
    assert sheet["A1"].fill.fgColor.rgb == "00FFA500"
    assert sheet["B1"].fill.fgColor.rgb == "0092D050"
    assert sheet["B2"].fill.fgColor.rgb == "00C6EFCE"
    assert sheet["B3"].value == "inst_name"
    assert sheet["A4"].value == "字段说明(请勿编辑)"
    assert sheet["D5"].value == "运行"
    assert sheet["D6"].value == "停止"
    assert list(loaded["状态"].values) == [("运行",), ("停止",)]
    validation = list(sheet.data_validations.dataValidation)
    assert len(validation) == 1
    assert str(validation[0].sqref) == "D5:D999"
    assert validation[0].formula1 == "='状态'!$A$1:$A2"
    assert sheet.sheet_format.defaultColWidth == 20


def test_file_fields_are_excluded_from_both_headers_and_rows(monkeypatch):
    monkeypatch.setattr("apps.cmdb.utils.export.is_file_attr_type", lambda attr_type: attr_type == "file")
    attrs = [
        {"attr_id": "file", "attr_name": "附件", "attr_type": "file"},
        {"attr_id": "inst_name", "attr_name": "实例名", "attr_type": "str"},
    ]
    sheet = openpyxl.load_workbook(
        Export(attrs, model_id="host").export_inst_list(
            [
                {"inst_name": "h1", "file": [{"id": "must-not-export"}]},
            ]
        )
    ).active
    assert [cell.value for cell in sheet[3]] == ["字段标识(请勿编辑)", "inst_name"]
    assert [cell.value for cell in sheet[5]] == [None, "h1"]


def test_empty_user_and_organization_export_blank_names_not_none_or_ids():
    attrs = [
        {"attr_id": "inst_name", "attr_name": "实例名", "attr_type": "str"},
        {
            "attr_id": "operator",
            "attr_name": "运维人员",
            "attr_type": "user",
            "option": [{"id": 7, "name": "alice", "username": "alice", "display_name": "张三"}],
        },
        {
            "attr_id": "developer",
            "attr_name": "开发人员",
            "attr_type": "user",
            "option": [{"id": 7, "name": "alice", "username": "alice", "display_name": "张三"}],
        },
        {
            "attr_id": "organization",
            "attr_name": "组织",
            "attr_type": "organization",
            "option": [{"id": 1, "name": "Default"}],
        },
        {
            "attr_id": "status",
            "attr_name": "状态",
            "attr_type": "enum",
            "option": [{"id": "up", "name": "已上线"}],
        },
    ]
    sheet = openpyxl.load_workbook(
        Export(attrs, model_id="system").export_inst_list(
            [
                {
                    "inst_name": "sys",
                    "operator": [7, None],
                    "developer": None,
                    "organization": None,
                    "status": ["up", "missing-id"],
                }
            ]
        )
    ).active
    assert [cell.value for cell in sheet[5]] == [None, "sys", "张三(alice)", None, None, "已上线"]
