"""把已勾选「Kubernetes 数据采集」的智能体改到 Kubernetes 工具。"""

from django.core.management import BaseCommand

from apps.opspilot.models import BotWorkFlow, ChatApplication, LLMSkill, SkillPackage, SkillTools

RETIRED_TOOL_NAME = "kubernetes_data_collection"
REPLACEMENT_TOOL_NAME = "kubernetes"
_TOOL_LIST_KEYS = ("tools", "tools_servers")


def rewrite_name_list(names):
    if not isinstance(names, list):
        return names, False
    changed = False
    result = []
    seen_replacement = REPLACEMENT_TOOL_NAME in names
    for name in names:
        if name == RETIRED_TOOL_NAME:
            changed = True
            if seen_replacement:
                continue
            result.append(REPLACEMENT_TOOL_NAME)
            seen_replacement = True
            continue
        result.append(name)
    return result, changed


def _is_retired_tool(entry, retired_id):
    if not isinstance(entry, dict):
        return False
    name = entry.get("rawName") or entry.get("name")
    params = entry.get("params") if isinstance(entry.get("params"), dict) else {}
    url = entry.get("url") or params.get("url") or ""
    if url == f"langchain:{RETIRED_TOOL_NAME}":
        return True
    if name == RETIRED_TOOL_NAME and ("kwargs" in entry or "params" in entry or "rawName" in entry or "id" in entry):
        return True
    return retired_id is not None and entry.get("id") == retired_id and name in (None, RETIRED_TOOL_NAME)


def rewrite_tool_list(tools, retired_id, replacement_id):
    if not isinstance(tools, list):
        return tools, False
    changed = False
    result = []
    seen_replacement = any(
        isinstance(entry, dict)
        and not _is_retired_tool(entry, retired_id)
        and (
            (entry.get("rawName") or entry.get("name")) == REPLACEMENT_TOOL_NAME
            or (replacement_id is not None and retired_id != replacement_id and entry.get("id") == replacement_id)
        )
        for entry in tools
    )
    for entry in tools:
        if not _is_retired_tool(entry, retired_id):
            rewritten, did = rewrite_value(entry, retired_id, replacement_id)
            result.append(rewritten)
            changed = changed or did
            continue
        changed = True
        if seen_replacement:
            continue
        updated = dict(entry)
        if updated.get("name") == RETIRED_TOOL_NAME:
            updated["name"] = REPLACEMENT_TOOL_NAME
        if updated.get("rawName") == RETIRED_TOOL_NAME:
            updated["rawName"] = REPLACEMENT_TOOL_NAME
        if replacement_id is not None and "id" in updated:
            updated["id"] = replacement_id
        params = updated.get("params")
        if isinstance(params, dict):
            params = dict(params)
            if params.get("name") == RETIRED_TOOL_NAME:
                params["name"] = REPLACEMENT_TOOL_NAME
            if params.get("url") == f"langchain:{RETIRED_TOOL_NAME}":
                params["url"] = f"langchain:{REPLACEMENT_TOOL_NAME}"
            updated["params"] = params
        if updated.get("url") == f"langchain:{RETIRED_TOOL_NAME}":
            updated["url"] = f"langchain:{REPLACEMENT_TOOL_NAME}"
        result.append(updated)
        seen_replacement = True
    return result, changed


def rewrite_value(value, retired_id, replacement_id):
    if isinstance(value, dict):
        updated = {}
        changed = False
        for key, item in value.items():
            if key == "required_tools" or (key in _TOOL_LIST_KEYS and isinstance(item, list) and all(isinstance(part, str) for part in item)):
                rewritten, did = rewrite_name_list(item)
            elif key in _TOOL_LIST_KEYS:
                rewritten, did = rewrite_tool_list(item, retired_id, replacement_id)
            else:
                rewritten, did = rewrite_value(item, retired_id, replacement_id)
            updated[key] = rewritten
            changed = changed or did
        return updated, changed
    if isinstance(value, list):
        updated = []
        changed = False
        for item in value:
            rewritten, did = rewrite_value(item, retired_id, replacement_id)
            updated.append(rewritten)
            changed = changed or did
        return updated, changed
    return value, False


def _save_json(row, field, value):
    setattr(row, field, value)
    row.save(update_fields=[field])


def retire_kubernetes_data_collection():
    collection = SkillTools.objects.filter(name=RETIRED_TOOL_NAME).first()
    kubernetes = SkillTools.objects.filter(name=REPLACEMENT_TOOL_NAME).first()
    retired_id = collection.pk if collection else None
    replacement_id = kubernetes.pk if kubernetes else (collection.pk if collection else None)
    changed_rows = 0

    for skill in LLMSkill.objects.all().iterator():
        tools, tools_changed = rewrite_tool_list(skill.tools, retired_id, replacement_id)
        packages, packages_changed = rewrite_value(skill.skill_packages, retired_id, replacement_id)
        if tools_changed:
            _save_json(skill, "tools", tools)
        if packages_changed:
            _save_json(skill, "skill_packages", packages)
        if tools_changed or packages_changed:
            changed_rows += 1

    for package in SkillPackage.objects.all().iterator():
        required, required_changed = rewrite_name_list(package.required_tools)
        manifest, manifest_changed = rewrite_value(package.manifest, retired_id, replacement_id)
        if required_changed:
            _save_json(package, "required_tools", required)
        if manifest_changed:
            _save_json(package, "manifest", manifest)
        if required_changed or manifest_changed:
            changed_rows += 1

    for workflow in BotWorkFlow.objects.all().iterator():
        flow_json, flow_changed = rewrite_value(workflow.flow_json, retired_id, replacement_id)
        web_json, web_changed = rewrite_value(workflow.web_json, retired_id, replacement_id)
        if flow_changed:
            _save_json(workflow, "flow_json", flow_json)
        if web_changed:
            _save_json(workflow, "web_json", web_json)
        if flow_changed or web_changed:
            changed_rows += 1

    for application in ChatApplication.objects.all().iterator():
        node_config, config_changed = rewrite_value(application.node_config, retired_id, replacement_id)
        if config_changed:
            _save_json(application, "node_config", node_config)
            changed_rows += 1

    tool_action = "absent"
    if collection and kubernetes:
        collection.delete()
        tool_action = "deleted"
    elif collection and kubernetes is None:
        params = dict(collection.params) if isinstance(collection.params, dict) else {}
        params["name"] = REPLACEMENT_TOOL_NAME
        params["url"] = f"langchain:{REPLACEMENT_TOOL_NAME}"
        collection.name = REPLACEMENT_TOOL_NAME
        collection.params = params
        collection.save(update_fields=["name", "params"])
        tool_action = "renamed"

    return {"changed_rows": changed_rows, "tool_action": tool_action}


class Command(BaseCommand):
    help = "把已勾选 Kubernetes 数据采集的智能体改到 Kubernetes 工具，并删除旧内置工具行。可重复执行。"

    def handle(self, *args, **options):
        result = retire_kubernetes_data_collection()
        self.stdout.write(self.style.SUCCESS(f"已改写 {result['changed_rows']} 条记录，旧工具行 {result['tool_action']}"))
