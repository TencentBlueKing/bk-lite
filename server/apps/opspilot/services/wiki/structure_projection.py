"""Wiki 结构版本和目录路径投影。写入方先在自己的事务内锁定知识库。"""

import hashlib
import json
from copy import deepcopy

from django.db.models import Max

from apps.opspilot.models import WikiDirectory, WikiGeneration, WikiGenerationPage, WikiStructureRevision


def snapshot_fingerprint(snapshot):
    canonical = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def create_structure_revision(knowledge_base, snapshot, fingerprint, actor, *, revision_no=None):
    if revision_no is None:
        latest = WikiStructureRevision.objects.filter(knowledge_base=knowledge_base).aggregate(value=Max("revision_no"))
        revision_no = (latest["value"] or 0) + 1
    return WikiStructureRevision.objects.create(
        knowledge_base=knowledge_base,
        revision_no=revision_no,
        structure_snapshot=snapshot,
        fingerprint=fingerprint,
        created_by=actor,
        updated_by=actor,
    )


def create_governance_candidate(knowledge_base, revision, *, base_generation, source_fingerprints, pipeline_version, actor):
    return WikiGeneration.objects.create(
        knowledge_base=knowledge_base,
        build_record=None,
        structure_revision=revision,
        base_generation=base_generation,
        rollback_of=None,
        kind="governance",
        structure_fingerprint=revision.fingerprint,
        pipeline_version=pipeline_version,
        source_fingerprints=deepcopy(source_fingerprints),
        status="preparing",
        created_by=actor,
        updated_by=actor,
    )


def _directory_index(knowledge_base_id, *, ordered=False):
    directories = WikiDirectory.objects.filter(knowledge_base_id=knowledge_base_id)
    if ordered:
        directories = directories.order_by("id")
    return {row["id"]: row for row in directories.values("id", "key", "name", "parent_id")}


def _breadcrumb(directory_id, rows, error_type, missing_field, missing_message):
    path = []
    seen = set()
    current = directory_id
    while current is not None:
        if current in seen:
            raise error_type("directory_cycle", "目录父链存在循环", details={"directory_id": directory_id})
        seen.add(current)
        row = rows.get(current)
        if row is None:
            raise error_type("directory_parent_missing", missing_message, details={"directory_id": directory_id, missing_field: current})
        path.append({"id": row["id"], "key": row["key"], "name": row["name"]})
        current = row["parent_id"]
    path.reverse()
    return path


def directory_breadcrumb(directory, *, error_type, missing_field):
    return _breadcrumb(directory.pk, _directory_index(directory.knowledge_base_id), error_type, missing_field, "目录父链不完整")


def refresh_generation_breadcrumbs(candidate, *, error_type, missing_field, missing_message="目录父链不完整"):
    rows = _directory_index(candidate.knowledge_base_id, ordered=True)
    members = list(candidate.page_members.select_related("directory").order_by("id"))
    paths = {}
    for member in members:
        directory_id = member.directory_id
        member.directory_key_snapshot = member.directory.key
        if directory_id not in paths:
            paths[directory_id] = _breadcrumb(directory_id, rows, error_type, missing_field, missing_message)
        member.directory_breadcrumb_snapshot = paths[directory_id]
    if members:
        WikiGenerationPage.objects.bulk_update(
            members,
            ["directory_key_snapshot", "directory_breadcrumb_snapshot"],
            batch_size=500,
        )
