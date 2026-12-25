import openpyxl
import pytest

XLSX = "apps/cmdb/support-files/model_config.xlsx"
DEVICE_SHEETS = [
    "attr-switch",
    "attr-router",
    "attr-firewall",
    "attr-loadbalance",
    "attr-physcial_server",
    "attr-security_device",
]
ORIGINAL_DEVICE_MODELS = ("switch", "router", "firewall", "loadbalance", "physcial_server")


def _attr_ids(sheet):
    ids = set()
    for row in sheet.iter_rows(min_row=3, values_only=True):
        if row and row[0]:
            ids.add(str(row[0]).strip())
    return ids


@pytest.mark.unit
def test_rack_has_location_for_row_and_col_parsing():
    wb = openpyxl.load_workbook(XLSX, read_only=True)
    ids = _attr_ids(wb["attr-rack"])
    assert "location" in ids


@pytest.mark.unit
def test_device_models_have_u_fields():
    wb = openpyxl.load_workbook(XLSX, read_only=True)
    for name in DEVICE_SHEETS:
        ids = _attr_ids(wb[name])
        assert "rack_u_start" in ids, name
        assert "u_size" in ids, name


def _attr_row(sheet, attr_id):
    for row in sheet.iter_rows(min_row=3, values_only=True):
        if row and row[0] == attr_id:
            return row
    return None


@pytest.mark.unit
def test_security_device_u_fields_match_switch():
    wb = openpyxl.load_workbook(XLSX, read_only=True)
    switch = wb["attr-switch"]
    security = wb["attr-security_device"]
    for attr_id in ("rack_u_start", "u_size"):
        switch_row = _attr_row(switch, attr_id)
        security_row = _attr_row(security, attr_id)
        assert switch_row is not None
        assert security_row is not None
        assert security_row[1] == switch_row[1]
        assert security_row[2] == switch_row[2]
        assert security_row[4] == switch_row[4]
    security_ids = _attr_ids(security)
    assert "cabinet" not in security_ids
    assert "room" not in security_ids


@pytest.mark.unit
def test_asso_rack_contains_security_device_and_keeps_original_five():
    wb = openpyxl.load_workbook(XLSX, read_only=True)
    rows = []
    for row in wb["asso-rack"].iter_rows(min_row=3, values_only=True):
        if row and row[0]:
            rows.append(row)
    by_dst = {row[1]: row for row in rows}
    for model_id in ORIGINAL_DEVICE_MODELS:
        assert by_dst[model_id][0] == "rack"
        assert by_dst[model_id][2] == "contains"
        assert by_dst[model_id][3] == "1:n"
        assert by_dst[model_id][4] is True
    security = by_dst["security_device"]
    assert security[0] == "rack"
    assert security[2] == "contains"
    assert security[3] == "1:n"
    assert security[4] is True
