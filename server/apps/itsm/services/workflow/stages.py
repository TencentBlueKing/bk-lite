def validate_stages(design):
    settings = design.get("settings") or {}
    if not isinstance(settings, dict):
        raise ValueError("流程设置无效")
    stages = settings.get("stages")
    if stages is None:
        return
    if not isinstance(stages, list) or len(stages) > 20:
        raise ValueError("流程阶段最多配置 20 个")
    valid_nodes = {node.get("id") for node in design.get("nodes") or [] if isinstance(node, dict) and node.get("type") not in {"start", "end"}}
    keys = set()
    assigned_nodes = set()
    for stage in stages:
        if not isinstance(stage, dict):
            raise ValueError("流程阶段配置无效")
        key, name, node_ids = stage.get("key"), stage.get("name"), stage.get("node_ids")
        if not isinstance(key, str) or not key.strip() or len(key) > 64 or key in keys:
            raise ValueError("流程阶段标识无效或重复")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 128:
            raise ValueError("流程阶段名称须为 1 到 128 个字符")
        if not isinstance(node_ids, list) or not node_ids or any(not isinstance(node_id, str) for node_id in node_ids):
            raise ValueError("每个流程阶段须选择节点")
        if any(node_id not in valid_nodes for node_id in node_ids):
            raise ValueError("流程阶段引用了不存在的节点")
        if any(node_id in assigned_nodes for node_id in node_ids) or len(node_ids) != len(set(node_ids)):
            raise ValueError("同一节点不能在流程阶段中重复分配")
        keys.add(key)
        assigned_nodes.update(node_ids)


def stage_progress(version, workflow, pending_ids, done_ids):
    settings = ((version.design or {}).get("settings") or {}) if version else {}
    if "stages" in settings:
        stages = settings["stages"] or []
    else:
        stages = list(workflow.stages.order_by("order", "id").values("key", "name", "node_ids"))
    result = []
    for stage in stages:
        node_ids = stage.get("node_ids") or []
        if any(node_id in pending_ids for node_id in node_ids):
            state = "current"
        elif node_ids and set(node_ids).issubset(done_ids):
            state = "done"
        else:
            state = "waiting"
        result.append({"key": stage["key"], "name": stage["name"], "state": state})
    return result
