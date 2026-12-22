"""准备全量重建资料，按固定版本交给 generation_rebuild_service 原子发布。"""

from apps.opspilot.models import BuildRecord, Material
from apps.opspilot.services.llm_context_budget import window_tokens_for_model_id
from apps.opspilot.services.wiki.build_service import (
    _canonical_title,
    _invoke_llm,
    _llm_extract_facts,
    _llm_generate_pages,
    _normalize_page_data_title,
    _source_chunks_with_offsets,
    _source_locator_for_page,
    _title_key,
    as_material_page_generation,
    generate_material_pages_with_budget,
    material_source_metadata,
)
from apps.opspilot.services.wiki.chat_material_service import is_chat_sourced_material
from apps.opspilot.services.wiki.conflict_candidate_routing_service import route_material_conflicts
from apps.opspilot.services.wiki.decision_service import compute_schema_fingerprint
from apps.opspilot.services.wiki.material_service import load_parsed_markdown
from apps.opspilot.services.wiki.wiki_budget_service import new_material_call_budget

_MAINTENANCE_METRIC_KEYS = (
    "relations",
    "indexed_pages",
    "indexed_chunks",
    "cleared_pages",
    "auto_resolved",
    "pruned_checks",
    "pruned_build_records",
)


def _combine_maintenance_stage(archive_stage, generated_stage):
    components = {
        name: dict(stage)
        for name, stage in (
            ("archive", archive_stage),
            ("generated", generated_stage),
        )
        if isinstance(stage, dict)
    }
    if len(components) == 1:
        return dict(next(iter(components.values())))
    statuses = {stage.get("status") for stage in components.values()}
    if "failed" in statuses:
        status = "failed"
    elif "pending" in statuses or "running" in statuses:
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
    errors = list(dict.fromkeys(stage.get("error") for stage in components.values() if stage.get("error")))
    if errors:
        result["error"] = "; ".join(errors)
    return result


def _combine_rebuild_maintenance(
    archive_maintenance,
    generated_maintenance,
    archived_page_ids,
    generated_page_ids,
    *,
    event="rebuild",
):
    """Combine delete-style archive cleanup and build-style generated-page maintenance."""
    if not archive_maintenance:
        return generated_maintenance or {}

    archive_maintenance = dict(archive_maintenance)
    generated_maintenance = dict(generated_maintenance or {})
    archive_stages = archive_maintenance.get("stages") if isinstance(archive_maintenance.get("stages"), dict) else {}
    generated_stages = generated_maintenance.get("stages") if isinstance(generated_maintenance.get("stages"), dict) else {}
    stages = {
        stage: _combine_maintenance_stage(archive_stages.get(stage), generated_stages.get(stage))
        for stage in dict.fromkeys([*archive_stages, *generated_stages])
    }
    maintenance_statuses = {
        archive_maintenance.get("status"),
        generated_maintenance.get("status"),
    }
    has_failure = "partial" in maintenance_statuses or any(stage.get("status") == "failed" for stage in stages.values())
    has_pending = bool({"pending", "running"}.intersection(maintenance_statuses))
    result = {
        "status": "partial" if has_failure else "pending" if has_pending else "success",
        "event": event,
        "affected_page_ids": list(dict.fromkeys([*archived_page_ids, *generated_page_ids])),
        "stages": stages,
        "archive": archive_maintenance,
    }
    if generated_maintenance:
        result["generated"] = generated_maintenance
    for key in _MAINTENANCE_METRIC_KEYS:
        values = [
            maintenance.get(key) for maintenance in (archive_maintenance, generated_maintenance) if isinstance(maintenance.get(key), (int, float))
        ]
        if values:
            result[key] = sum(values)
    return result


def running_build_record(kb):
    return BuildRecord.objects.filter(knowledge_base=kb, status="running").order_by("-id").first()


def create_rebuild_record(kb, operator=""):
    return BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="rebuild",
        operator=operator,
        inputs={"introduction_len": len(kb.introduction or "")},
        stage="queued",
        status="running",
    )


def _mark_rebuild_generating(build, kb, operator):
    build.operator = operator or build.operator
    build.inputs = {
        **(build.inputs or {}),
        "introduction_len": len(kb.introduction or ""),
        "source_trace": {"materials": []},
    }
    build.stage = "generating"
    build.status = "running"
    build.progress = 0
    build.errors = []
    build.save(update_fields=["operator", "inputs", "stage", "status", "progress", "errors", "updated_at"])


def _material_snapshot_hash(material):
    current_version = getattr(material, "current_version", None)
    return (getattr(current_version, "content_hash", "") or material.content_hash or "").strip()


def _material_text(material):
    return (load_parsed_markdown(material) or material.ai_summary or material.text_content or "").strip()


def _generate_pages(
    kb,
    material,
    text,
    llm_model_id,
    generator,
    *,
    structure_revision=None,
    classification_root_id=None,
):
    if generator is not None:
        return generator(material) or [], None, []
    source_metadata = material_source_metadata(material)
    if structure_revision is not None:
        budget = new_material_call_budget(material.pk, window_tokens=window_tokens_for_model_id(llm_model_id))
        generation = as_material_page_generation(
            generate_material_pages_with_budget(
                kb,
                text,
                llm_model_id,
                budget=budget,
                structure_revision=structure_revision,
                classification_root_id=classification_root_id,
                source_metadata=source_metadata,
            )
        )
        return generation.pages, budget, generation.skipped
    facts = _llm_extract_facts(text, llm_model_id)
    return (
        _llm_generate_pages(
            kb,
            facts or text,
            llm_model_id,
            structure_revision=structure_revision,
            classification_root_id=classification_root_id,
            source_metadata=source_metadata,
            contact_source_text=text,
        )
        or [],
        None,
        [],
    )


def _disambiguate_prepared_source_titles(kb, prepared_materials):
    """Keep one source identity per material before a batch is applied."""

    topic_title_keys = {
        _title_key(prepared_page["page_data"].get("title"), kb)
        for prepared_material in prepared_materials
        for prepared_page in prepared_material["pages"]
        if prepared_page["page_data"].get("page_type") != "source"
    }
    claimed_source_keys = set()
    for prepared_material in prepared_materials:
        material_id = prepared_material["material_id"]
        for prepared_page in prepared_material["pages"]:
            page_data = prepared_page["page_data"]
            if page_data.get("page_type") != "source":
                continue
            original_title = str(page_data.get("title") or "").strip()
            source_title = original_title
            source_key = _title_key(source_title, kb)
            if source_key in topic_title_keys or source_key in claimed_source_keys:
                source_title = _canonical_title(kb, f"资料：{original_title}")
                source_key = _title_key(source_title, kb)
            if source_key in topic_title_keys or source_key in claimed_source_keys:
                source_title = _canonical_title(kb, f"资料：{original_title} · {material_id}")
                source_key = _title_key(source_title, kb)
            if source_title != original_title:
                page_data["title"] = source_title
                body_lines = str(page_data.get("body") or "").splitlines()
                if body_lines and body_lines[0].strip() == f"# {original_title}":
                    body_lines[0] = f"# {source_title}"
                    page_data["body"] = "\n".join(body_lines)
                # Any comparison was routed with the former title. A batch-only
                # disambiguation must not reuse that identity decision.
                prepared_page["comparison"] = None
            claimed_source_keys.add(source_key)


def _prepare_rebuild(
    kb,
    llm_model_id,
    generator,
    *,
    structure_revision=None,
    classification_root_id=None,
):
    """在任何核心写事务前完成全部资料读取、切块与 LLM 生成。"""
    prepared = []
    schema_fingerprint = compute_schema_fingerprint(kb)
    materials = list(Material.objects.filter(knowledge_base=kb).select_related("current_version").order_by("id"))
    for material in materials:
        text = _material_text(material)
        source_chunks = _source_chunks_with_offsets(text)
        pages = []
        generated_pages, material_budget, skipped = _generate_pages(
            kb,
            material,
            text,
            llm_model_id,
            generator,
            structure_revision=structure_revision,
            classification_root_id=classification_root_id,
        )
        conflict_routing = None
        if material_budget is not None:
            conflict_routing = route_material_conflicts(
                None,
                generated_pages,
                llm_model_id=llm_model_id,
                budget=material_budget,
                invoke_llm=_invoke_llm,
                base_generation_id=kb.active_generation_id,
                chat_sourced=is_chat_sourced_material(material),
            )
        budget_trace = material_budget.trace() if material_budget is not None else {}
        for incoming_index, page_data in enumerate(generated_pages):
            if not page_data.get("title"):
                continue
            normalized = _normalize_page_data_title(kb, page_data)
            locator = _source_locator_for_page(
                material,
                text,
                normalized,
                chunks=source_chunks,
            )
            pages.append(
                {
                    "page_data": normalized,
                    "locator": locator,
                    "comparison": (conflict_routing.comparisons.get(incoming_index) if conflict_routing is not None else None),
                }
            )
        prepared.append(
            {
                "material": material,
                "material_id": material.id,
                "material_version_id": material.current_version_id,
                "material_content_hash": _material_snapshot_hash(material),
                "material_updated_at": material.updated_at,
                "source_chunks": source_chunks,
                "pages": pages,
                "budget_trace": budget_trace,
                "conflict_routing": (
                    {
                        "compact_candidate_count": conflict_routing.compact_candidate_count,
                        "evidence_page_ids": list(conflict_routing.evidence_page_ids),
                        "old_evidence_tokens": conflict_routing.old_evidence_tokens,
                        "overflow_count": conflict_routing.overflow_count,
                        "llm_called": conflict_routing.llm_called,
                        "unresolved_incoming_indexes": list(conflict_routing.unresolved_incoming_indexes),
                    }
                    if conflict_routing is not None
                    else {}
                ),
                "skipped": list(skipped or []),
            }
        )
    _disambiguate_prepared_source_titles(kb, prepared)
    return {
        "schema_fingerprint": schema_fingerprint,
        "material_ids": [material.id for material in materials],
        "materials": prepared,
    }


def rebuild_knowledge_base_with_generation(
    kb,
    llm_model_id=None,
    operator="",
    generator=None,
    build=None,
    classification_root_id=None,
    frozen_identity=None,
):
    """Generation-truth 全量重建入口；实现延迟导入以避免服务循环依赖。"""

    from apps.opspilot.services.wiki.generation_rebuild_service import rebuild_with_generation

    return rebuild_with_generation(
        kb,
        llm_model_id=llm_model_id,
        operator=operator,
        generator=generator,
        build=build,
        classification_root_id=classification_root_id,
        frozen_identity=frozen_identity,
    )


def rebuild_knowledge_base(
    kb,
    llm_model_id=None,
    operator="",
    generator=None,
    build=None,
):
    """Rebuild and atomically publish one complete generation."""

    return rebuild_knowledge_base_with_generation(
        kb,
        llm_model_id=llm_model_id,
        operator=operator,
        generator=generator,
        build=build,
    )
