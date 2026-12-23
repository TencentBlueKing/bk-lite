"""K8S 工作负载模型种子：采集写入的 workload_type 必须能在枚举里显示。"""

import ast
import json

import pandas as pd
import pytest

from apps.cmdb.display_field.handler import DisplayFieldConverter

MODEL_CONFIG = "apps/cmdb/support-files/model_config.xlsx"
WORKLOAD_TYPE_OPTIONS = [
    {"id": "deployment", "name": "Deployment"},
    {"id": "statefulset", "name": "StatefulSet"},
    {"id": "daemonset", "name": "DaemonSet"},
    {"id": "job", "name": "Job"},
    {"id": "cronjob", "name": "Cronjob"},
    {"id": "replicaset", "name": "ReplicaSet"},
]


def _parse_option(raw):
    if isinstance(raw, list):
        return raw
    text = str(raw)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return ast.literal_eval(text)


@pytest.mark.unit
def test_k8s_workload_type_enum_includes_replicaset():
    attrs = pd.read_excel(MODEL_CONFIG, sheet_name="attr-k8s_workload", header=1)
    row = attrs[attrs["attr_id"].astype(str) == "workload_type"].iloc[0]
    assert str(row["attr_type"]) == "enum"
    assert _parse_option(row["option"]) == WORKLOAD_TYPE_OPTIONS


@pytest.mark.unit
def test_k8s_workload_replicaset_enum_displays_as_replicaset():
    attrs = pd.read_excel(MODEL_CONFIG, sheet_name="attr-k8s_workload", header=1)
    row = attrs[attrs["attr_id"].astype(str) == "workload_type"].iloc[0]
    options = _parse_option(row["option"])
    assert DisplayFieldConverter.convert_enum("replicaset", options) == "ReplicaSet"
    assert DisplayFieldConverter.convert_enum("deployment", options) == "Deployment"
