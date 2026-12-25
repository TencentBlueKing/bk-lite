"""补齐云采集任务到插件注册表的分派契约。"""

from types import SimpleNamespace

import pytest

from apps.cmdb.collection.collect_tasks import aliyun, aws, job_collect, qcloud
from apps.cmdb.collection.collect_tasks.databases import DBCollect
from apps.cmdb.collection.collect_tasks.host import HostCollect
from apps.cmdb.collection.collect_tasks.middleware import MiddlewareCollect
from apps.cmdb.collection.collect_tasks.registry import RegisteredCollect
from apps.cmdb.constants.constants import CollectPluginTypes


pytestmark = pytest.mark.unit


def test_legacy_builtin_imports_share_registered_runner():
    assert HostCollect is DBCollect is MiddlewareCollect is RegisteredCollect


@pytest.mark.parametrize(
    ("module", "collector_class"),
    [
        (aliyun, aliyun.AliyunCollect),
        (aws, aws.AWSCollect),
        (qcloud, qcloud.QCloudCollect),
    ],
)
def test_cloud_collectors_resolve_plugin_from_task_type_and_model(
    monkeypatch, module, collector_class
):
    calls = []
    plugin = object()
    monkeypatch.setattr(
        module,
        "get_collection_plugin",
        lambda task_type, model_id: (
            calls.append((task_type, model_id)),
            plugin,
        )[1],
    )
    collector = collector_class.__new__(collector_class)
    collector.task = SimpleNamespace(task_type="cloud")
    collector.model_id = "host"

    assert collector.get_collect_plugin() is plugin
    assert calls == [("cloud", "host")]


@pytest.mark.parametrize(
    ("task_type", "runner"),
    [
        (CollectPluginTypes.HOST, "RegisteredCollect"),
        (CollectPluginTypes.DB, "RegisteredCollect"),
        (CollectPluginTypes.MIDDLEWARE, "RegisteredCollect"),
        (CollectPluginTypes.VM, "RegisteredCollect"),
        (CollectPluginTypes.CUSTOM_SCRIPT, "CustomScriptCollect"),
    ],
)
def test_job_dispatch_passes_task_to_runner(monkeypatch, task_type, runner):
    calls = []
    result = object()

    def run(instance_id, *, task):
        calls.append((instance_id, task))
        return lambda: result

    monkeypatch.setattr(job_collect, runner, run)
    task = SimpleNamespace(id=42, task_type=task_type)

    assert job_collect.JobCollect(task, default_metrics=["unused"]).main() is result
    assert calls == [(42, task)]


def test_job_dispatch_rejects_unknown_task_type():
    task = SimpleNamespace(id=44, task_type="unknown")
    with pytest.raises(KeyError, match="unknown"):
        job_collect.JobCollect(task).main()
