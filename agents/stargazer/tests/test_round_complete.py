"""轮次完成标记契约测试。"""

import logging

import pytest
from core.collection.contracts import RunSummary
from core.collection.round_complete import (
    ROUND_COMPLETE_METRIC,
    SNAPSHOT_CONTRACT_LABEL,
    SNAPSHOT_CONTRACT_VERSION,
    build_round_complete_labels,
    build_round_complete_prometheus,
    is_complete_round,
    publish_round_complete_marker,
    resolve_round_marker_identity,
    round_complete_skip_reason,
)
from core.collection.runtime import CollectionRequest


def test_build_round_complete_prometheus_uses_stable_labels_and_round_ts():
    payload = build_round_complete_prometheus(
        round_ts=1_700_000_000,
        completed_at_ms=1_700_000_100_000,
        instance_id="cmdb_12",
        model_id="vmware_vc",
        extra_labels={
            "collection_role": "topology",
            SNAPSHOT_CONTRACT_LABEL: "1",
            "run_attempt_id": "attempt-1",
            "collection_run_attempt_id": "attempt-1",
        },
    )

    assert f"# TYPE {ROUND_COMPLETE_METRIC} gauge" in payload
    assert 'instance_id="cmdb_12"' in payload
    assert 'model_id="vmware_vc"' in payload
    assert 'collection_role="topology"' in payload
    assert f'{SNAPSHOT_CONTRACT_LABEL}="{SNAPSHOT_CONTRACT_VERSION}"' in payload
    assert f'{SNAPSHOT_CONTRACT_LABEL}="1"' not in payload
    assert "run_attempt_id" not in payload
    assert "collection_run_attempt_id" not in payload
    assert payload.strip().endswith("1700000000 1700000100000")


def test_complete_round_requires_every_target_to_collect_and_publish_successfully():
    complete = RunSummary(
        total=2,
        collection_succeeded=2,
        collection_failed=0,
        unreachable=0,
        deferred=0,
        skipped=0,
        publish_succeeded=2,
    )
    partial = RunSummary(
        total=2,
        collection_succeeded=1,
        collection_failed=0,
        unreachable=1,
        deferred=0,
        skipped=0,
        publish_succeeded=2,
    )

    assert is_complete_round(complete) is True
    assert is_complete_round(partial) is False


def test_complete_round_rejects_successful_targets_without_publishable_metrics():
    empty_success = RunSummary(
        total=1,
        collection_succeeded=1,
        collection_failed=0,
        unreachable=0,
        deferred=0,
        skipped=0,
        publish_succeeded=0,
        publish_not_applicable=1,
    )

    assert is_complete_round(empty_success) is False


@pytest.mark.parametrize(
    ("request_params", "summary", "expected"),
    (
        (
            {"model_id": "host", "tags": {"instance_id": "agent-1"}},
            RunSummary(1, 1, 0, 0, 0, 0, publish_succeeded=1),
            "not_applicable",
        ),
        (
            {"model_id": "network", "collect_task_id": 7},
            RunSummary(2, 1, 0, 1, 0, 0, publish_succeeded=1, publish_not_applicable=1),
            None,
        ),
        (
            {"model_id": "network", "collect_task_id": 7},
            RunSummary(1, 1, 0, 0, 0, 0, publish_not_applicable=1),
            "no_publishable_metrics",
        ),
        (
            {"model_id": "network", "collect_task_id": 7},
            RunSummary(1, 1, 0, 0, 0, 0, publish_unknown=1),
            "delivery_unknown",
        ),
        (
            {"model_id": "network", "collect_task_id": 7},
            RunSummary(1, 1, 0, 0, 0, 0, publish_succeeded=1),
            None,
        ),
    ),
)
def test_round_complete_skip_reason_distinguishes_contract_failures(
    request_params,
    summary,
    expected,
):
    request = CollectionRequest(
        task_id="reason",
        plugin_ref="network.config",
        targets=("10.0.0.1",),
        params=request_params,
    )

    assert round_complete_skip_reason(request, summary) == expected


def test_round_complete_marker_carries_round_key_and_drops_attempt_id():
    payload = build_round_complete_prometheus(
        round_ts=1_700_000_111,
        instance_id="cmdb_15",
        model_id="mysql",
        extra_labels={"round_key": "round-15", "run_attempt_id": "attempt-9"},
    )

    assert 'round_key="round-15"' in payload
    assert "attempt-9" not in payload


def test_build_round_complete_labels_keeps_round_key():
    labels = build_round_complete_labels(
        {
            "collection_role": "device",
            "channel_config_version": 3,
            "collect_task_id": 15,
            "round_key": "round-15",
            "run_attempt_id": "attempt-9",
        }
    )

    assert labels["round_key"] == "round-15"
    assert "run_attempt_id" not in labels


def test_build_round_complete_labels_excludes_per_run_attempt_identity():
    labels = build_round_complete_labels(
        {
            "collection_role": "topology",
            "channel_config_version": 7,
            "collect_task_id": 42,
            "run_attempt_id": "attempt-9",
            "collection_run_attempt_id": "attempt-9",
        }
    )

    assert labels == {
        "collection_role": "topology",
        "channel_config_version": 7,
        "collect_task_id": 42,
        SNAPSHOT_CONTRACT_LABEL: SNAPSHOT_CONTRACT_VERSION,
    }


def test_resolve_round_marker_identity_requires_cmdb_instance():
    assert resolve_round_marker_identity({"model_id": "host"}) is None
    assert resolve_round_marker_identity({"tags": {"instance_id": "monitor_1"}, "model_id": "host"}) is None
    assert resolve_round_marker_identity({"collect_task_id": 9, "model_id": "network", "callback_subject": "cb"}) is None
    assert resolve_round_marker_identity({"tags": {"instance_id": "cmdb_9"}, "model_id": "network"}) == ("cmdb_9", "network")
    assert resolve_round_marker_identity({"collect_task_id": 9, "model_id": "aliyun"}) == ("cmdb_9", "aliyun")


@pytest.mark.asyncio
async def test_publish_round_complete_marker_after_success():
    published = []

    async def fake_publish(ctx, metrics_data, params, task_id):
        published.append((metrics_data, params, task_id))
        return 1

    request = CollectionRequest(
        task_id="run-1",
        plugin_ref="vmware_vc.info",
        targets=("vc.example",),
        params={
            "model_id": "vmware_vc",
            "collection_role": "topology",
            "tags": {"instance_id": "cmdb_42", "instance_type": "cmdb_vmware"},
        },
    )

    ok = await publish_round_complete_marker(request, 1_700_000_111, metrics_publish=fake_publish)

    assert ok is True
    assert len(published) == 1
    metrics_data, params, task_id = published[0]
    assert task_id == "run-1"
    assert params["tags"]["instance_id"] == "cmdb_42"
    assert params["tags"]["collection_role"] == "topology"
    assert params["tags"][SNAPSHOT_CONTRACT_LABEL] == SNAPSHOT_CONTRACT_VERSION
    assert "cmdb_round_complete" in metrics_data
    assert "1700000111" in metrics_data
    assert f'{SNAPSHOT_CONTRACT_LABEL}="{SNAPSHOT_CONTRACT_VERSION}"' in metrics_data


def _five_published_one_failed_summary():
    return RunSummary(
        total=6,
        collection_succeeded=5,
        collection_failed=1,
        unreachable=0,
        deferred=0,
        skipped=0,
        publish_succeeded=5,
        publish_not_applicable=1,
    )


def _topology_request(**params):
    payload = {"model_id": "network_topo", "collect_task_id": 7, "collection_role": "topology"}
    payload.update(params)
    return CollectionRequest(
        task_id="topo-partial",
        plugin_ref="network_topo.config",
        targets=tuple(f"10.0.0.{index}" for index in range(1, 7)),
        params=payload,
    )


@pytest.mark.asyncio
async def test_topology_round_complete_publishes_when_one_target_fails():
    summary = _five_published_one_failed_summary()
    request = _topology_request()
    published = []

    async def fake_publish(_ctx, metrics_data, params, _task_id):
        published.append((metrics_data, params))
        return 1

    assert is_complete_round(summary) is False
    assert round_complete_skip_reason(request, summary) is None
    ok = await publish_round_complete_marker(
        request,
        1_700_000_111,
        metrics_publish=fake_publish,
        snapshot_complete=is_complete_round(summary),
    )

    assert ok is True
    metrics_data, params = published[0]
    assert SNAPSHOT_CONTRACT_LABEL not in params["tags"]
    assert SNAPSHOT_CONTRACT_LABEL not in metrics_data


def test_device_round_complete_publishes_incomplete_snapshot_when_one_target_fails():
    summary = _five_published_one_failed_summary()
    request = CollectionRequest(
        task_id="device-partial",
        plugin_ref="network.config",
        targets=("10.0.0.1",),
        params={"model_id": "network", "collect_task_id": 7, "collection_role": "device"},
    )

    assert round_complete_skip_reason(request, summary) is None
    assert is_complete_round(summary) is False


def test_topology_round_complete_skips_when_nothing_was_published():
    summary = RunSummary(
        total=6,
        collection_succeeded=0,
        collection_failed=6,
        unreachable=0,
        deferred=0,
        skipped=0,
        publish_succeeded=0,
        publish_not_applicable=6,
    )

    assert round_complete_skip_reason(_topology_request(), summary) == "no_publishable_metrics"


def test_topology_round_complete_still_blocks_unknown_delivery():
    summary = _five_published_one_failed_summary()
    summary = RunSummary(
        total=summary.total,
        collection_succeeded=summary.collection_succeeded,
        collection_failed=summary.collection_failed,
        unreachable=0,
        deferred=0,
        skipped=0,
        publish_succeeded=4,
        publish_not_applicable=1,
        publish_unknown=1,
    )

    assert round_complete_skip_reason(_topology_request(), summary) == "delivery_unknown"


@pytest.mark.asyncio
async def test_partial_topology_marker_omits_snapshot_contract():
    published = []

    async def fake_publish(ctx, metrics_data, params, task_id):
        published.append((metrics_data, params, task_id))
        return 1

    request = CollectionRequest(
        task_id="run-partial",
        plugin_ref="network_topo.config",
        targets=("10.0.0.1", "10.0.0.2"),
        params={
            "model_id": "network_topo",
            "collection_role": "topology",
            "collect_task_id": 7,
        },
    )

    ok = await publish_round_complete_marker(
        request,
        1_700_000_111,
        metrics_publish=fake_publish,
        snapshot_complete=False,
    )

    assert ok is True
    metrics_data, params, _task_id = published[0]
    assert SNAPSHOT_CONTRACT_LABEL not in params["tags"]
    assert SNAPSHOT_CONTRACT_LABEL not in metrics_data


@pytest.mark.asyncio
async def test_publish_round_complete_marker_skips_non_cmdb():
    published = []

    async def fake_publish(*_args, **_kwargs):
        published.append(True)
        return 1

    request = CollectionRequest(
        task_id="run-2",
        plugin_ref="host.monitor",
        targets=("10.0.0.1",),
        params={"model_id": "host", "tags": {"instance_id": "agent-1"}},
    )

    ok = await publish_round_complete_marker(request, 1_700_000_222, metrics_publish=fake_publish)

    assert ok is False
    assert published == []


@pytest.mark.asyncio
async def test_publish_round_complete_marker_owns_safe_failure_log(monkeypatch, caplog):
    sensitive_sentinel = "SECRET_NATS_PAYLOAD"

    async def boom(*_args, **_kwargs):
        raise RuntimeError(sensitive_sentinel)

    request = CollectionRequest(
        task_id="run-3",
        plugin_ref="network.config",
        targets=("10.0.0.2",),
        params={"model_id": "network", "collect_task_id": 7},
    )

    test_logger = logging.getLogger("test.stargazer.round_complete")
    monkeypatch.setattr("core.collection.round_complete.logger", test_logger)
    with caplog.at_level(logging.ERROR, logger=test_logger.name):
        ok = await publish_round_complete_marker(request, 1_700_000_333, metrics_publish=boom)

    assert ok is False
    records = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(records) == 1
    record = records[0]
    assert record.msg == ("event=round_complete_marker_failed instance_id=%s model_id=%s " "round_ts=%s failed_stage=%s error_type=%s")
    assert record.args == (
        "cmdb_7",
        "network",
        1_700_000_333,
        "round_complete_marker_publish",
        "RuntimeError",
    )
    assert record.exc_info is not None
    assert sensitive_sentinel not in caplog.text
