"""合并 Wiki 维护重试的阶段、分区及并发更新结果。"""

_MAINTENANCE_STAGE_COUNT_KEYS = {
    "relations": ("relations",),
    "page_embedding": ("indexed_pages", "cleared_pages"),
    "chunk_embedding": ("indexed_chunks", "cleared_pages"),
    "check_sweep": ("auto_resolved",),
    "deleted_page_prune": ("pruned_checks", "pruned_build_records"),
}
_PARTITIONED_MAINTENANCE_KEYS = ("archive", "generated", "invalidated", "shared")
_MAINTENANCE_METRIC_KEYS = (
    "relations",
    "indexed_pages",
    "indexed_chunks",
    "cleared_pages",
    "auto_resolved",
    "pruned_checks",
    "pruned_build_records",
)


def _maintenance_status_from_stages(stages):
    stage_values = [stage for stage in (stages or {}).values() if isinstance(stage, dict)]
    return "partial" if any(stage.get("status") == "failed" for stage in stage_values) else "success"


def merge_selected_maintenance_retry(previous, retry_result, selected_stages):
    if not selected_stages:
        return retry_result

    merged = dict(previous or {})
    merged["event"] = retry_result.get("event", "maintenance_retry")
    merged["affected_page_ids"] = retry_result.get("affected_page_ids") or merged.get("affected_page_ids") or []
    merged_stages = dict(merged.get("stages") if isinstance(merged.get("stages"), dict) else {})
    retry_stages = retry_result.get("stages") if isinstance(retry_result.get("stages"), dict) else {}
    for stage in selected_stages:
        if stage in retry_stages:
            merged_stages[stage] = retry_stages[stage]
    merged["stages"] = merged_stages
    for stage in selected_stages:
        for count_key in _MAINTENANCE_STAGE_COUNT_KEYS.get(stage, ()):
            if count_key in retry_result:
                merged[count_key] = retry_result[count_key]
    merged["last_retry"] = {
        "stages": selected_stages,
        "status": retry_result.get("status", "success"),
    }
    merged["status"] = _maintenance_status_from_stages(merged_stages)
    return merged


def _combine_stage(stages, *, rebuild):
    components = {name: dict(stage) for name, stage in stages.items() if isinstance(stage, dict)}
    if len(components) == 1:
        return next(iter(components.values()))

    statuses = {stage.get("status") for stage in components.values()}
    if "failed" in statuses:
        status = "failed"
    elif rebuild and statuses.intersection({"pending", "running"}):
        status = "pending"
    elif "success" in statuses:
        status = "success"
    else:
        status = "skipped"
    result = {
        "status": status,
        "count": sum(stage.get("count", 0) for stage in components.values()),
        "components": components,
    }
    errors = [stage.get("error") for stage in components.values() if stage.get("error")]
    if errors:
        result["error"] = "; ".join(dict.fromkeys(errors) if rebuild else errors)
    return result


def combine_retry_partitions(partitions, page_ids):
    """历史重建与资料删除记录沿用各自的失败、等待和错误去重规则。"""
    rebuild = "archive" in partitions
    if rebuild and not partitions["archive"]:
        return partitions["generated"] or {}

    parts = {key: dict(value) for key, value in partitions.items() if value}
    stages_by_part = {key: part["stages"] for key, part in parts.items() if isinstance(part.get("stages"), dict)}
    stage_names = dict.fromkeys(stage for stages in stages_by_part.values() for stage in stages)
    stages = {
        name: _combine_stage({key: items.get(name) for key, items in stages_by_part.items()}, rebuild=rebuild)
        for name in stage_names
    }
    statuses = {part.get("status") for part in parts.values()}
    failed = "partial" in statuses or (not rebuild and "failed" in statuses) or any(stage.get("status") == "failed" for stage in stages.values())
    pending = statuses.intersection({"pending", "running"})
    result = {
        "status": "partial" if failed else "pending" if pending else "success",
        "event": "maintenance_retry",
        "affected_page_ids": page_ids,
        "stages": stages,
        **parts,
    }
    for key in _MAINTENANCE_METRIC_KEYS:
        values = [part[key] for part in parts.values() if isinstance(part.get(key), (int, float))]
        if values:
            result[key] = sum(values)
    return result


def merge_retry_with_latest(
    latest_maintenance,
    retry_maintenance,
    selected_stages,
    *,
    partitioned,
):
    if not partitioned:
        return merge_selected_maintenance_retry(
            latest_maintenance,
            retry_maintenance,
            selected_stages,
        )
    if not selected_stages:
        return retry_maintenance

    merged = dict(latest_maintenance or {})
    for key, value in retry_maintenance.items():
        if key not in _PARTITIONED_MAINTENANCE_KEYS:
            merged[key] = value
    for key in _PARTITIONED_MAINTENANCE_KEYS:
        retry_partition = retry_maintenance.get(key)
        if not isinstance(retry_partition, dict):
            continue
        latest_partition = merged.get(key)
        latest_partition = latest_partition if isinstance(latest_partition, dict) else {}
        merged[key] = merge_selected_maintenance_retry(
            latest_partition,
            retry_partition,
            selected_stages,
        )
    return merged
