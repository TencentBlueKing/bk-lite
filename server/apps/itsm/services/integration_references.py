"""按域列出动作在流程与表单版本中的引用，供目录展示及停用保护使用。"""

from django.db.models import F, Q

from apps.itsm.models.form import FormVersion
from apps.itsm.models.workflow import WorkflowVersion


def _fields(schema, item_id, labels=()):
    for field in schema.get("fields", []) if isinstance(schema, dict) else []:
        yield from _field(field, item_id, labels)


def _field(field, item_id, labels):
    if not isinstance(field, dict):
        return
    path = (*labels, str(field.get("label") or field.get("key") or "字段"))
    fetch = field.get("fetch") or {}
    if isinstance(fetch, dict):
        for key, binding in (("integration_id", "fieldFetch"), ("transform_id", "transform")):
            if str(fetch.get(key)) == str(item_id):
                yield {"location": " / ".join(path), "binding": binding}
    for child in field.get("children") or []:
        yield from _field(child, item_id, path)


def references(item):
    """只扫描当前草稿、当前发布版及仍有工单的历史流程版本。"""
    result = []
    workflows = (
        WorkflowVersion.objects.filter(domain=item.domain)
        .filter(Q(is_published=False) | Q(pk=F("workflow__current_version_id")) | Q(tickets__isnull=False))
        .distinct()
        .select_related("workflow")
        .order_by("workflow_id", "-version_no")
    )
    draft_workflows = set()
    for version in workflows.iterator(chunk_size=200):
        if not version.is_published:
            if version.workflow_id in draft_workflows:
                continue
            draft_workflows.add(version.workflow_id)
        design = version.design if isinstance(version.design, dict) else {}
        for node in design.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            auto = node.get("auto") or {}
            if isinstance(auto, dict) and auto.get("kind") == "integration" and str(auto.get("integration_id")) == str(item.id):
                result.append(
                    {
                        "source": "workflow",
                        "owner_id": version.workflow_id,
                        "owner_name": version.workflow.name,
                        "version_no": version.version_no,
                        "published": version.is_published,
                        "location": str(node.get("name") or node.get("id") or "自动节点"),
                        "binding": "autoNode",
                    }
                )
        for field in _fields(design.get("form_schema"), item.id):
            result.append(
                {
                    "source": "workflow",
                    "owner_id": version.workflow_id,
                    "owner_name": version.workflow.name,
                    "version_no": version.version_no,
                    "published": version.is_published,
                    **field,
                }
            )
    forms = (
        FormVersion.objects.filter(domain=item.domain)
        .filter(Q(is_published=False) | Q(pk=F("form__current_version_id")))
        .select_related("form")
        .order_by("form_id", "-version_no")
    )
    draft_forms = set()
    for version in forms.iterator(chunk_size=200):
        if not version.is_published:
            if version.form_id in draft_forms:
                continue
            draft_forms.add(version.form_id)
        for field in _fields(version.schema, item.id):
            result.append(
                {
                    "source": "form",
                    "owner_id": version.form_id,
                    "owner_name": version.form.name,
                    "version_no": version.version_no,
                    "published": version.is_published,
                    **field,
                }
            )
    return result
