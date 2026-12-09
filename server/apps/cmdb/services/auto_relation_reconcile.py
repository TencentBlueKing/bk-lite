import time

from apps.cmdb.constants.constants import INSTANCE, INSTANCE_ASSOCIATION
from apps.cmdb.graph.drivers.graph_client import GraphClient
from apps.cmdb.models.auto_relation_pending import AutoRelationPending
from apps.cmdb.services.auto_relation_rule import (
    AUTO_RELATION_MATCHING_RULE_CONTAINS,
    AUTO_RELATION_MATCHING_RULE_EXACT,
    AUTO_RELATION_MATCHING_RULE_IEXACT,
    AUTO_RELATION_RULE_FIELD,
    AutoRelationMatchPair,
    AutoRelationRule,
    normalize_auto_relation_tag_key,
    parse_auto_relation_rule_set,
)
from apps.cmdb.services.auto_relation_targets import TargetSnapshot
from apps.cmdb.services.model_graph_query import model_association_info_search, model_association_search
from apps.cmdb.validators.field_validator import encode_collected_tag, split_collected_tag
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import cmdb_logger as logger

AUTO_RELATION_EDGE_SOURCE = "auto_rule"
AUTO_RELATION_EDGE_SOURCE_FIELD = "association_source"
AUTO_RELATION_EDGE_RULE_ID_FIELD = "auto_rule_model_asst_id"
INSTANCE_RECONCILE_TASK = "apps.cmdb.tasks.celery_tasks.reconcile_instance_auto_association_task"
INSTANCE_BATCH_RECONCILE_TASK = "apps.cmdb.tasks.celery_tasks.reconcile_instances_auto_association_task"
RULE_FULL_SYNC_TASK = "apps.cmdb.tasks.celery_tasks.full_sync_auto_association_rule_task"
INCOMING_FULL_SYNC_TASK = "apps.cmdb.tasks.celery_tasks.sync_incoming_auto_association_task"
AUTO_RELATION_BATCH_SIZE = 500
AUTO_RELATION_SOURCE_BUDGET = 2000
AUTO_RELATION_ROUND_SECONDS = 60
AUTO_RELATION_INDEX_FIELDS = ("model_id", "ip_addr")


def _tag_values_for_key(tag_field, tag_key: str) -> list[str]:
    """从编码后的 tag 列表取出指定 key 的非空值，供匹配与 TargetSnapshot 索引复用。"""
    key = normalize_auto_relation_tag_key(tag_key)
    if not key or not isinstance(tag_field, (list, tuple)):
        return []
    values = []
    for item in tag_field:
        parsed = split_collected_tag(str(item))
        if not parsed:
            continue
        item_key, item_value = parsed
        if normalize_auto_relation_tag_key(item_key) == key and item_value:
            values.append(item_value)
    return values


def schedule_instance_auto_relation_reconcile(
    instance_ids: list[int] | tuple[int, ...] | set[int] | None,
    *,
    model_id: str | None = None,
    changed_fields: list[str] | tuple[str, ...] | set[str] | None = None,
    changed_fields_by_instance: dict | None = None,
) -> None:
    """登记待重算实例。

    未提供 model_id 时保持原行为，只插实例行。提供 model_id 后，没有启用的出向规则，
    或变更字段与匹配字段不相交时，不再插入。changed_fields 为空表示字段未知（创建、
    旧调用），目标侧规则全部登记；给出字段时只登记被命中的目标侧规则。
    """
    normalized_ids = AutoRelationRuleReconcileService._normalize_instance_ids(instance_ids)
    if not normalized_ids:
        return
    if not model_id:
        AutoRelationPending.objects.bulk_create(
            [AutoRelationPending(instance_id=instance_id) for instance_id in normalized_ids],
            ignore_conflicts=True,
        )
        return

    normalized_model_id = str(model_id).strip()
    if not normalized_model_id:
        return
    fields_by_instance = _changed_fields_for_instances(normalized_ids, changed_fields, changed_fields_by_instance)
    try:
        has_source_rules, source_fields = AutoRelationRuleReconcileService.source_match_fields(normalized_model_id)
        destination_rules = AutoRelationRuleReconcileService.destination_rules(normalized_model_id)
    except Exception:
        logger.exception(
            "[AutoRelationRule] rule lookup failed, record instances only, model_id=%s",
            normalized_model_id,
        )
        AutoRelationPending.objects.bulk_create(
            [AutoRelationPending(instance_id=instance_id) for instance_id in normalized_ids],
            ignore_conflicts=True,
        )
        return

    pending_instances = []
    pending_rules = []
    for instance_id in normalized_ids:
        fields = fields_by_instance[instance_id]
        if has_source_rules and (fields is None or source_fields.intersection(fields)):
            pending_instances.append(instance_id)
        for rule_id, destination_fields in destination_rules:
            if fields is None or destination_fields.intersection(fields):
                pending_rules.append(rule_id)
    if pending_instances:
        AutoRelationPending.objects.bulk_create(
            [AutoRelationPending(instance_id=instance_id) for instance_id in pending_instances],
            ignore_conflicts=True,
        )
    schedule_rule_auto_relation_full_sync(pending_rules)


def _changed_fields_for_instances(instance_ids, changed_fields, changed_fields_by_instance) -> dict[int, set[str] | None]:
    shared = None if changed_fields is None else {str(field) for field in changed_fields if str(field or "").strip()}
    supplied = {}
    for key, value in (changed_fields_by_instance or {}).items():
        try:
            supplied[int(key)] = value
        except (TypeError, ValueError):
            continue
    fields_by_instance: dict[int, set[str] | None] = {}
    for instance_id in instance_ids:
        if instance_id in supplied:
            raw_fields = supplied[instance_id]
            fields_by_instance[instance_id] = None if raw_fields is None else {str(field) for field in raw_fields if str(field or "").strip()}
        else:
            fields_by_instance[instance_id] = shared
    return fields_by_instance


def schedule_rule_auto_relation_full_sync(model_asst_ids: list[str] | tuple[str, ...] | set[str] | None) -> None:
    normalized_ids = []
    for model_asst_id in list(model_asst_ids or []):
        normalized_id = str(model_asst_id or "").strip()
        if not normalized_id or normalized_id in normalized_ids:
            continue
        normalized_ids.append(normalized_id)
    if not normalized_ids:
        return
    AutoRelationPending.objects.bulk_create(
        [AutoRelationPending(model_asst_id=model_asst_id) for model_asst_id in normalized_ids],
        ignore_conflicts=True,
    )


def schedule_incoming_rule_full_sync_by_model_ids(model_ids: list[str] | tuple[str, ...] | set[str] | None) -> None:
    normalized_model_ids = []
    for model_id in list(model_ids or []):
        normalized_id = str(model_id or "").strip()
        if not normalized_id or normalized_id in normalized_model_ids:
            continue
        normalized_model_ids.append(normalized_id)

    if not normalized_model_ids:
        return

    rule_ids: list[str] = []
    for model_id in normalized_model_ids:
        for model_asst_id in AutoRelationRuleReconcileService._list_enabled_rule_ids_by_dst_model(model_id):
            if model_asst_id not in rule_ids:
                rule_ids.append(model_asst_id)

    schedule_rule_auto_relation_full_sync(rule_ids)


def _claim_pending(field: str, limit: int | None = None) -> list:
    query = AutoRelationPending.objects.filter(**{f"{field}__isnull": False}).order_by("id").values_list("id", field)
    if limit is not None:
        query = query[:limit]
    rows = list(query)
    if not rows:
        return []
    AutoRelationPending.objects.filter(id__in=[row[0] for row in rows]).delete()
    return [row[1] for row in rows]


def _restore_pending_instances(instance_ids: list[int]) -> None:
    if not instance_ids:
        return
    AutoRelationPending.objects.bulk_create(
        [AutoRelationPending(instance_id=instance_id) for instance_id in instance_ids],
        ignore_conflicts=True,
    )


def _restore_pending_rules(model_asst_ids: list[str]) -> None:
    if not model_asst_ids:
        return
    AutoRelationPending.objects.bulk_create(
        [AutoRelationPending(model_asst_id=model_asst_id) for model_asst_id in model_asst_ids],
        ignore_conflicts=True,
    )


def _drain_instance_rows(deadline: float) -> int:
    done = 0
    deferred: list[int] = []
    claimed: list[int] = []
    try:
        while True:
            instance_ids = _claim_pending("instance_id", AUTO_RELATION_BATCH_SIZE)
            if not instance_ids:
                break
            claimed.extend(instance_ids)
            summary = AutoRelationRuleReconcileService.reconcile_for_instances(instance_ids, schedule_incoming=False)
            failed_ids = []
            for item in summary.get("failed") or []:
                instance_id = item.get("instance_id")
                if instance_id in instance_ids and instance_id not in failed_ids:
                    failed_ids.append(instance_id)
            succeeded = [instance_id for instance_id in instance_ids if instance_id not in failed_ids]
            deferred.extend(failed_ids)
            done += len(succeeded)
            if time.monotonic() >= deadline:
                break
    except Exception:
        _restore_pending_instances(list(dict.fromkeys(claimed)))
        raise
    _restore_pending_instances(deferred)
    return done


def _drain_rule_rows(deadline: float) -> int:
    rule_ids = list(AutoRelationPending.objects.filter(model_asst_id__isnull=False).order_by("id").values_list("model_asst_id", flat=True))
    done: list[str] = []
    try:
        for model_asst_id in rule_ids:
            if time.monotonic() >= deadline:
                break
            summary = AutoRelationRuleReconcileService.full_sync_rule(model_asst_id)
            if summary.get("done", True):
                AutoRelationPending.objects.filter(model_asst_id=model_asst_id).delete()
                done.append(model_asst_id)
    except Exception:
        raise
    return len(done)


def ensure_auto_relation_query_indexes() -> None:
    """给自动关联用到的点查字段建索引。已存在时静默跳过。"""
    try:
        with GraphClient() as graph:
            ensure = getattr(graph, "ensure_node_property_index", None)
            if not callable(ensure):
                return
            for field in AUTO_RELATION_INDEX_FIELDS:
                ensure(INSTANCE, field)
    except Exception:
        logger.exception("[AutoRelationRule] ensure query indexes failed")


def drain_auto_relation_pending() -> dict:
    """排空待重算名单。实例按批重算已登记的出向规则，规则行只同步入队时点名的规则。"""
    ensure_auto_relation_query_indexes()
    deadline = time.monotonic() + AUTO_RELATION_ROUND_SECONDS
    stage = "reconcile_instances"
    try:
        instances_done = _drain_instance_rows(deadline)
        stage = "full_sync_rules"
        rules_done = _drain_rule_rows(deadline)
    except Exception as exc:
        logger.exception(
            "[AutoRelationRule] pending drain failed, failed_stage=%s, error_type=%s",
            stage,
            type(exc).__name__,
        )
        raise
    paused = time.monotonic() >= deadline and AutoRelationPending.objects.exists()
    if instances_done or rules_done or paused:
        logger.info(
            "[AutoRelationRule] pending drain finished, instances=%s, rules=%s, paused=%s",
            instances_done,
            rules_done,
            paused,
        )
    return {"instances": instances_done, "rules": rules_done, "paused": paused, "success": True}


class AutoRelationRuleReconcileService:
    @staticmethod
    def _normalize_instance_ids(instance_ids) -> list[int]:
        normalized_ids = []
        seen = set()
        for instance_id in list(instance_ids or []):
            try:
                normalized_id = int(instance_id)
            except (TypeError, ValueError):
                continue
            if normalized_id <= 0 or normalized_id in seen:
                continue
            normalized_ids.append(normalized_id)
            seen.add(normalized_id)
        return normalized_ids

    @staticmethod
    def _matches_pair(source_value, target_value, pair: AutoRelationMatchPair) -> bool:
        if pair.dst_tag_key:
            return any(
                AutoRelationRuleReconcileService._matches_scalar(source_value, item_value, pair)
                for item_value in _tag_values_for_key(target_value, pair.dst_tag_key)
            )
        return AutoRelationRuleReconcileService._matches_scalar(source_value, target_value, pair)

    @staticmethod
    def _matches_scalar(source_value, target_value, pair: AutoRelationMatchPair) -> bool:
        if pair.matching_rule == AUTO_RELATION_MATCHING_RULE_EXACT:
            return source_value == target_value
        if source_value is None or target_value is None:
            return False
        if pair.matching_rule == AUTO_RELATION_MATCHING_RULE_IEXACT:
            return str(source_value).strip().lower() == str(target_value).strip().lower()
        if pair.matching_rule == AUTO_RELATION_MATCHING_RULE_CONTAINS:
            return str(source_value).strip() in str(target_value).strip()
        logger.warning(
            "[AutoRelationRule] unsupported matching_rule skipped, matching_rule=%s, src_field_id=%s, dst_field_id=%s",
            pair.matching_rule,
            pair.src_field_id,
            pair.dst_field_id,
        )
        return False

    @staticmethod
    def _get_mapping(association: dict) -> str:
        return str(association.get("mapping") or "n:n")

    @staticmethod
    def _is_empty_value(value) -> bool:
        if value is None:
            return True
        if isinstance(value, str):
            return value.strip() == ""
        if isinstance(value, (list, dict, tuple, set)):
            return len(value) == 0
        return False

    @staticmethod
    def _query_instances_by_conditions(conditions: list[dict], fields: list[str] | None = None) -> list[dict]:
        instances = []
        cursor = None
        with GraphClient() as ag:
            while True:
                page_conditions = list(conditions)
                if cursor is not None:
                    page_conditions.append({"field": "id", "type": "id>", "value": cursor})
                page, _ = ag.query_entity(
                    INSTANCE,
                    page_conditions,
                    page={"skip": 0, "limit": AUTO_RELATION_BATCH_SIZE},
                    fields=fields,
                    include_count=False,
                )
                instances.extend(page)
                if len(page) < AUTO_RELATION_BATCH_SIZE:
                    break
                cursor = page[-1]["_id"]
        return instances

    @classmethod
    def _query_instances_by_model(cls, model_id: str, fields: list[str] | None = None) -> list[dict]:
        return cls._query_instances_by_conditions(
            [{"field": "model_id", "type": "str=", "value": model_id}],
            fields=fields,
        )

    @staticmethod
    def _in_query_type(values: list) -> str | None:
        query_type = None
        for value in values:
            if isinstance(value, bool) or isinstance(value, (list, dict, tuple, set)):
                return None
            if isinstance(value, int):
                current = "int[]"
            elif isinstance(value, str):
                current = "str[]"
            else:
                return None
            if query_type is None:
                query_type = current
            elif query_type != current:
                return None
        return query_type

    @classmethod
    def _query_instances_by_values(cls, model_id: str, field: str, values: list, fields: list[str] | None = None) -> list[dict]:
        unique_values = []
        for value in values:
            if cls._is_empty_value(value) or value in unique_values:
                continue
            unique_values.append(value)
        if not unique_values:
            return []
        query_type = cls._in_query_type(unique_values)
        if query_type is None:
            return cls._query_instances_by_model(model_id, fields=fields)
        return cls._query_instances_by_conditions(
            [
                {"field": "model_id", "type": "str=", "value": model_id},
                {"field": field, "type": query_type, "value": unique_values},
            ],
            fields=fields,
        )

    @classmethod
    def _query_instances_by_tag_values(cls, model_id: str, field: str, values: list, fields: list[str] | None = None) -> list[dict]:
        unique_values = []
        for value in values:
            if not value or value in unique_values:
                continue
            unique_values.append(value)
        if not unique_values:
            return []
        rows_by_id = {}
        batch = AUTO_RELATION_BATCH_SIZE
        for offset in range(0, len(unique_values), batch):
            chunk = unique_values[offset : offset + batch]
            for row in cls._query_instances_by_conditions(
                [
                    {"field": "model_id", "type": "str=", "value": model_id},
                    {"field": field, "type": "list_any[]", "value": chunk},
                ],
                fields=fields,
            ):
                rows_by_id[row["_id"]] = row
        return list(rows_by_id.values())

    @staticmethod
    def _query_existing_edges_for_source(model_asst_id: str, src_inst_uuid: str) -> list[dict]:
        with GraphClient() as ag:
            return ag.query_edge(
                INSTANCE_ASSOCIATION,
                [
                    {"field": "model_asst_id", "type": "str=", "value": model_asst_id},
                    {"field": "src_inst_uuid", "type": "str=", "value": src_inst_uuid},
                ],
            )

    @staticmethod
    def _query_existing_edges_for_sources(src_inst_uuids: list[str], model_asst_ids: list[str]) -> list[dict]:
        uuids = list(dict.fromkeys(uuid for uuid in src_inst_uuids if uuid))
        rule_ids = list(dict.fromkeys(rule_id for rule_id in model_asst_ids if rule_id))
        if not uuids or not rule_ids:
            return []
        edges = []
        batch = AUTO_RELATION_BATCH_SIZE
        with GraphClient() as ag:
            for uuid_offset in range(0, len(uuids), batch):
                uuid_chunk = uuids[uuid_offset : uuid_offset + batch]
                for rule_offset in range(0, len(rule_ids), batch):
                    rule_chunk = rule_ids[rule_offset : rule_offset + batch]
                    edges.extend(
                        ag.query_edge(
                            INSTANCE_ASSOCIATION,
                            [
                                {"field": "src_inst_uuid", "type": "str[]", "value": uuid_chunk},
                                {"field": "model_asst_id", "type": "str[]", "value": rule_chunk},
                            ],
                        )
                    )
        return edges

    @staticmethod
    def _edge_source_key(src_inst_uuid, model_asst_id) -> tuple[str, str]:
        return (str(src_inst_uuid or ""), str(model_asst_id or ""))

    @staticmethod
    def _edges_keyed_by_source_and_rule(edges: list[dict]) -> dict[tuple[str, str], list[dict]]:
        keyed: dict[tuple[str, str], list[dict]] = {}
        for edge in edges:
            keyed.setdefault(AutoRelationRuleReconcileService._edge_source_key(edge.get("src_inst_uuid"), edge.get("model_asst_id")), []).append(edge)
        return keyed

    @staticmethod
    def _prefetched_existing_edges(source_instance: dict, model_asst_id: str, edges_by_key: dict[tuple[str, str], list[dict]]):
        uuid = source_instance.get("inst_uuid")
        if not uuid:
            return None
        return edges_by_key.get(AutoRelationRuleReconcileService._edge_source_key(uuid, model_asst_id), [])

    @staticmethod
    def _single_exact_dest_field(rules) -> str | None:
        dest_fields = set()
        for rule in rules:
            for pair in rule.match_pairs:
                if pair.matching_rule != AUTO_RELATION_MATCHING_RULE_EXACT:
                    return None
                if pair.dst_tag_key:
                    return None
                dest_fields.add(pair.dst_field_id)
        if len(dest_fields) != 1:
            return None
        return next(iter(dest_fields))

    @staticmethod
    def _exact_tag_lookup(rules) -> tuple[str, tuple[str, ...]] | None:
        """全部匹配对都是 exact + dst_tag_key 且目标字段相同时，按编码后的 key:value 做 list_any 回查。"""
        dest_fields = set()
        tag_keys = []
        seen_keys = set()
        for rule in rules:
            for pair in rule.match_pairs:
                if pair.matching_rule != AUTO_RELATION_MATCHING_RULE_EXACT or not pair.dst_tag_key:
                    return None
                dest_fields.add(pair.dst_field_id)
                if pair.dst_tag_key not in seen_keys:
                    seen_keys.add(pair.dst_tag_key)
                    tag_keys.append(pair.dst_tag_key)
        if len(dest_fields) != 1 or not tag_keys:
            return None
        return next(iter(dest_fields)), tuple(tag_keys)

    @staticmethod
    def _encode_match_tag(tag_key: str, value) -> str | None:
        if AutoRelationRuleReconcileService._is_empty_value(value):
            return None
        if isinstance(value, (list, dict, tuple, set)):
            return None
        return encode_collected_tag(normalize_auto_relation_tag_key(tag_key), str(value).strip())

    @staticmethod
    def _matching_fields(rules, side):
        return sorted({"inst_uuid", "model_id"} | {getattr(pair, f"{side}_field_id") for rule in rules for pair in rule.match_pairs})

    @classmethod
    def _collect_exact_source_values(cls, rules_by_model, instances, dest_model_id: str, dest_field: str) -> list:
        instances_by_model: dict[str, list[dict]] = {}
        for instance in instances:
            instances_by_model.setdefault(instance.get("model_id"), []).append(instance)
        values = []
        for src_model, associations in rules_by_model.items():
            for association, rules in associations:
                if association.get("dst_model_id") != dest_model_id:
                    continue
                for rule in rules:
                    for pair in rule.match_pairs:
                        if pair.dst_field_id != dest_field:
                            continue
                        for instance in instances_by_model.get(src_model, []):
                            value = instance.get(pair.src_field_id)
                            if cls._is_empty_value(value) or value in values:
                                continue
                            values.append(value)
        return values

    @classmethod
    def _collect_encoded_tag_values(cls, rules_by_model, instances, dest_model_id: str, dest_field: str, dest_tag_keys) -> list[str]:
        instances_by_model: dict[str, list[dict]] = {}
        for instance in instances:
            instances_by_model.setdefault(instance.get("model_id"), []).append(instance)
        allowed_keys = set(dest_tag_keys)
        values: list[str] = []
        for src_model, associations in rules_by_model.items():
            for association, rules in associations:
                if association.get("dst_model_id") != dest_model_id:
                    continue
                for rule in rules:
                    for pair in rule.match_pairs:
                        if pair.dst_field_id != dest_field or pair.dst_tag_key not in allowed_keys:
                            continue
                        for instance in instances_by_model.get(src_model, []):
                            encoded = cls._encode_match_tag(pair.dst_tag_key, instance.get(pair.src_field_id))
                            if not encoded or encoded in values:
                                continue
                            values.append(encoded)
        return values

    @classmethod
    def _prepare_target_snapshots(cls, rules_by_model, instances=None):
        fields_by_model = {}
        rules_by_dest = {}
        for associations in rules_by_model.values():
            for association, rules in associations:
                dest_model_id = association["dst_model_id"]
                fields_by_model.setdefault(dest_model_id, set()).update(cls._matching_fields(rules, "dst"))
                rules_by_dest.setdefault(dest_model_id, []).extend(rules)
        snapshots = {}
        source_instances = list(instances or [])
        for model, fields in fields_by_model.items():
            dest_field = cls._single_exact_dest_field(rules_by_dest[model]) if source_instances else None
            tag_lookup = cls._exact_tag_lookup(rules_by_dest[model]) if source_instances else None
            if dest_field:
                values = cls._collect_exact_source_values(rules_by_model, source_instances, model, dest_field)
                rows = cls._query_instances_by_values(model, dest_field, values, fields=sorted(fields))
            elif tag_lookup:
                tag_field, tag_keys = tag_lookup
                encoded = cls._collect_encoded_tag_values(rules_by_model, source_instances, model, tag_field, tag_keys)
                rows = cls._query_instances_by_tag_values(model, tag_field, encoded, fields=sorted(fields))
            else:
                # contains/iexact 或多种目标字段时仍读全量目标；删边靠源 UUID 上的已有边，不靠这张快照是否含旧目标。
                rows = cls._query_instances_by_model(model, fields=sorted(fields))
            snapshots[model] = TargetSnapshot(rows)
        return snapshots

    @classmethod
    def source_match_fields(cls, model_id: str) -> tuple[bool, set[str]]:
        rules = cls._list_enabled_rules_by_src_model(model_id)
        fields = {pair.src_field_id for _association, rule_list in rules for rule in rule_list for pair in rule.match_pairs if pair.src_field_id}
        return bool(rules), fields

    @classmethod
    def destination_rules(cls, model_id: str) -> list[tuple[str, set[str]]]:
        result = []
        for association in model_association_search(model_id):
            if association.get("dst_model_id") != model_id:
                continue
            rule_set = parse_auto_relation_rule_set(association.get(AUTO_RELATION_RULE_FIELD))
            enabled_rules = [rule for rule in (rule_set.rules if rule_set else []) if rule.enabled]
            if not enabled_rules:
                continue
            model_asst_id = str(association.get("model_asst_id") or "").strip()
            if not model_asst_id:
                continue
            fields = {pair.dst_field_id for rule in enabled_rules for pair in rule.match_pairs if pair.dst_field_id}
            result.append((model_asst_id, fields))
        return result

    @classmethod
    def _list_enabled_rules_by_src_model(cls, model_id: str) -> list[tuple[dict, list[AutoRelationRule]]]:
        associations = model_association_search(model_id)
        result = []
        for association in associations:
            if association.get("src_model_id") != model_id:
                continue
            rule_set = parse_auto_relation_rule_set(association.get(AUTO_RELATION_RULE_FIELD))
            if not rule_set:
                continue
            enabled_rules = [rule for rule in rule_set.rules if rule.enabled]
            if not enabled_rules:
                continue
            result.append((association, enabled_rules))
        return result

    @classmethod
    def _list_enabled_rule_ids_by_dst_model(cls, model_id: str) -> list[str]:
        associations = model_association_search(model_id)
        result = []
        for association in associations:
            if association.get("dst_model_id") != model_id:
                continue
            rule_set = parse_auto_relation_rule_set(association.get(AUTO_RELATION_RULE_FIELD))
            if not rule_set or not any(rule.enabled for rule in rule_set.rules):
                continue
            model_asst_id = str(association.get("model_asst_id") or "").strip()
            if model_asst_id and model_asst_id not in result:
                result.append(model_asst_id)
        return result

    @classmethod
    def _calculate_desired_target_ids(
        cls,
        source_instance: dict,
        association: dict,
        rules: list[AutoRelationRule],
        target_instances: list[dict] | TargetSnapshot | None = None,
    ) -> set[int]:
        candidate_targets = target_instances if target_instances is not None else cls._query_instances_by_model(association["dst_model_id"])
        snapshot = candidate_targets if isinstance(candidate_targets, TargetSnapshot) else TargetSnapshot(candidate_targets)
        desired_ids: set[int] = set()
        for rule in rules:
            source_fields_ready = True
            for pair in rule.match_pairs:
                if cls._is_empty_value(source_instance.get(pair.src_field_id)):
                    source_fields_ready = False
                    break
            if not source_fields_ready:
                continue

            for target_instance in snapshot.candidates(source_instance, rule):
                matched = True
                for pair in rule.match_pairs:
                    if not cls._matches_pair(
                        source_instance.get(pair.src_field_id),
                        target_instance.get(pair.dst_field_id),
                        pair,
                    ):
                        matched = False
                        break
                if matched:
                    desired_ids.add(target_instance["_id"])
        return desired_ids

    @classmethod
    def cleanup_auto_edges_by_rule(cls, model_asst_id: str) -> int:
        with GraphClient() as ag:
            edges = ag.query_edge(
                INSTANCE_ASSOCIATION,
                [
                    {
                        "field": AUTO_RELATION_EDGE_SOURCE_FIELD,
                        "type": "str=",
                        "value": AUTO_RELATION_EDGE_SOURCE,
                    },
                    {
                        "field": AUTO_RELATION_EDGE_RULE_ID_FIELD,
                        "type": "str=",
                        "value": model_asst_id,
                    },
                ],
            )
            for edge in edges:
                ag.delete_edge(edge["_id"])
        return len(edges)

    @classmethod
    def _log_ambiguity(cls, association: dict, source_instance: dict, desired_target_ids: set[int], reason: str) -> None:
        logger.warning(
            "[AutoRelationRule] ambiguous match skipped, model_asst_id=%s, src_inst_id=%s, mapping=%s, desired_target_ids=%s, reason=%s",
            association.get("model_asst_id"),
            source_instance.get("_id"),
            cls._get_mapping(association),
            sorted(desired_target_ids),
            reason,
        )

    @classmethod
    def _filter_desired_targets_for_mapping(
        cls,
        association: dict,
        source_instance: dict,
        desired_target_ids: set[int],
        target_claims: dict[int, int] | None = None,
    ) -> tuple[set[int], int]:
        mapping = cls._get_mapping(association)
        if not desired_target_ids:
            return desired_target_ids, 0

        conflict_count = 0
        if mapping in {"n:1", "1:1"} and len(desired_target_ids) > 1:
            cls._log_ambiguity(association, source_instance, desired_target_ids, "multiple targets matched under constrained mapping")
            return set(), 1

        if mapping in {"1:n", "1:1"} and target_claims is not None:
            filtered_target_ids: set[int] = set()
            for dst_inst_id in desired_target_ids:
                claimed_by = target_claims.get(dst_inst_id)
                if claimed_by is not None and claimed_by != source_instance["_id"]:
                    conflict_count += 1
                    logger.warning(
                        "[AutoRelationRule] destination collision skipped, model_asst_id=%s, dst_inst_id=%s, src_inst_id=%s, claimed_by=%s",
                        association.get("model_asst_id"),
                        dst_inst_id,
                        source_instance.get("_id"),
                        claimed_by,
                    )
                    continue
                filtered_target_ids.add(dst_inst_id)
                target_claims[dst_inst_id] = source_instance["_id"]
            return filtered_target_ids, conflict_count

        return desired_target_ids, conflict_count

    @classmethod
    def reconcile_source_instance(
        cls,
        source_instance: dict,
        association: dict,
        rules: list[AutoRelationRule],
        target_instances: list[dict] | TargetSnapshot | None = None,
        target_claims: dict[int, int] | None = None,
        existing_edges: list[dict] | None = None,
        *,
        phase: str = "full",
    ) -> dict:
        model_asst_id = association["model_asst_id"]
        if target_instances is None:
            target_instances = cls._query_instances_by_model(association["dst_model_id"], fields=cls._matching_fields(rules, "dst"))
        snapshot = target_instances if isinstance(target_instances, TargetSnapshot) else TargetSnapshot(target_instances)
        if existing_edges is None:
            existing_edges = cls._query_existing_edges_for_source(model_asst_id, source_instance["inst_uuid"])
        auto_edges = [
            edge
            for edge in existing_edges
            if edge.get(AUTO_RELATION_EDGE_SOURCE_FIELD) == AUTO_RELATION_EDGE_SOURCE and edge.get(AUTO_RELATION_EDGE_RULE_ID_FIELD) == model_asst_id
        ]
        all_existing_target_uuids = {edge.get("dst_inst_uuid") for edge in existing_edges}
        if phase not in {"full", "delete", "create"}:
            raise ValueError(f"unsupported reconcile phase: {phase}")

        desired_target_ids = cls._calculate_desired_target_ids(source_instance, association, rules, target_instances=snapshot)
        # 删除看源自己是否还匹配，不用其他源的占用把仍匹配的自动边清掉。
        # 多目标歧义仍会把期望清空，因此该路径下的旧自动边继续删除。
        desired_target_ids, mapping_conflicts = cls._filter_desired_targets_for_mapping(
            association,
            source_instance,
            desired_target_ids,
            target_claims=None if phase == "delete" else target_claims,
        )

        summary = {
            "model_asst_id": model_asst_id,
            "src_inst_id": source_instance["_id"],
            "desired": len(desired_target_ids),
            "created": 0,
            "deleted": 0,
            "skipped": 0,
            "conflicts": mapping_conflicts,
        }

        if phase != "create":
            desired_target_uuids = {snapshot.by_id[target_id]["inst_uuid"] for target_id in desired_target_ids}
            for edge in auto_edges:
                if edge.get("dst_inst_uuid") in desired_target_uuids:
                    continue
                with GraphClient() as ag:
                    ag.delete_edge(edge["_id"])
                summary["deleted"] += 1

        if phase == "delete":
            return summary

        for dst_inst_id in desired_target_ids:
            dst_inst_uuid = snapshot.by_id[dst_inst_id]["inst_uuid"]
            if dst_inst_uuid in all_existing_target_uuids:
                summary["skipped"] += 1
                continue

            edge_data = {
                "model_asst_id": model_asst_id,
                "src_model_id": association["src_model_id"],
                "src_inst_id": source_instance["_id"],
                "src_inst_uuid": source_instance["inst_uuid"],
                "dst_model_id": association["dst_model_id"],
                "dst_inst_id": dst_inst_id,
                "dst_inst_uuid": dst_inst_uuid,
                "asst_id": association.get("asst_id"),
                AUTO_RELATION_EDGE_SOURCE_FIELD: AUTO_RELATION_EDGE_SOURCE,
                AUTO_RELATION_EDGE_RULE_ID_FIELD: model_asst_id,
            }

            try:
                from apps.cmdb.services.instance import InstanceManage

                InstanceManage.check_asso_mapping(edge_data)
                with GraphClient() as ag:
                    ag.create_edge(
                        INSTANCE_ASSOCIATION,
                        edge_data["src_inst_id"],
                        INSTANCE,
                        edge_data["dst_inst_id"],
                        INSTANCE,
                        edge_data,
                        "model_asst_id",
                    )
                summary["created"] += 1
                all_existing_target_uuids.add(dst_inst_uuid)
            except BaseAppException as exc:
                summary["conflicts"] += 1
                logger.warning(
                    "[AutoRelationRule] skip creating auto association, model_asst_id=%s, src_inst_id=%s, dst_inst_id=%s, reason=%s",
                    model_asst_id,
                    source_instance["_id"],
                    dst_inst_id,
                    getattr(exc, "message", str(exc)),
                )

        return summary

    @classmethod
    def reconcile_for_instances(cls, instance_ids: list[int], schedule_incoming: bool = True) -> dict:
        normalized_ids = cls._normalize_instance_ids(instance_ids)
        summary = {
            "requested": len(normalized_ids),
            "instances": 0,
            "missing": [],
            "source_rules": 0,
            "full_sync_rules": 0,
            "created": 0,
            "deleted": 0,
            "skipped": 0,
            "conflicts": 0,
            "failed": [],
            "success": True,
        }
        if not normalized_ids:
            return summary

        with GraphClient() as ag:
            instances, _ = ag.query_entity(
                INSTANCE,
                [{"field": "id", "type": "id[]", "value": normalized_ids}],
            )

        instances_by_id = {int(instance["_id"]): instance for instance in instances}
        summary["instances"] = len(instances_by_id)
        summary["missing"] = [instance_id for instance_id in normalized_ids if instance_id not in instances_by_id]
        # 目标侧规则跨实例去重，每条规则本轮只全量同步一次。
        incoming_rule_ids = []

        model_ids = list(dict.fromkeys(instance["model_id"] for instance in instances))
        rules_by_model = {model: cls._list_enabled_rules_by_src_model(model) for model in model_ids}
        targets_by_model = cls._prepare_target_snapshots(rules_by_model, instances)
        incoming_by_model = {model: cls._list_enabled_rule_ids_by_dst_model(model) for model in model_ids} if schedule_incoming else {}
        rule_ids = list(
            dict.fromkeys(
                association["model_asst_id"]
                for associations in rules_by_model.values()
                for association, _rules in associations
                if association.get("model_asst_id")
            )
        )
        edges_by_key = cls._edges_keyed_by_source_and_rule(
            cls._query_existing_edges_for_sources(
                [instance.get("inst_uuid") for instance in instances],
                rule_ids,
            )
        )

        for instance_id in normalized_ids:
            instance = instances_by_id.get(instance_id)
            if not instance:
                continue
            try:
                for association, rules in rules_by_model[instance["model_id"]]:
                    item_summary = cls.reconcile_source_instance(
                        instance,
                        association,
                        rules,
                        target_instances=targets_by_model[association["dst_model_id"]],
                        existing_edges=cls._prefetched_existing_edges(instance, association["model_asst_id"], edges_by_key),
                    )
                    summary["source_rules"] += 1
                    summary["created"] += item_summary["created"]
                    summary["deleted"] += item_summary["deleted"]
                    summary["skipped"] += item_summary["skipped"]
                    summary["conflicts"] += item_summary["conflicts"]

                for model_asst_id in incoming_by_model.get(instance["model_id"], []):
                    if model_asst_id not in incoming_rule_ids:
                        incoming_rule_ids.append(model_asst_id)
            except Exception as exc:
                logger.exception(
                    "[AutoRelationRule] batch instance reconcile failed, instance_id=%s",
                    instance_id,
                )
                summary["failed"].append({"instance_id": instance_id, "error": str(getattr(exc, "message", exc))})

        if incoming_rule_ids:
            schedule_rule_auto_relation_full_sync(incoming_rule_ids)
        summary["full_sync_rules"] = len(incoming_rule_ids)
        summary["success"] = not summary["failed"]
        return summary

    @classmethod
    def reconcile_for_instance(cls, instance_id: int) -> dict:
        with GraphClient() as ag:
            instance = ag.query_entity_by_id(instance_id)

        if not instance:
            logger.warning("[AutoRelationRule] instance not found, skip reconcile. instance_id=%s", instance_id)
            return {
                "instance_id": instance_id,
                "source_rules": 0,
                "full_sync_rules": 0,
                "created": 0,
                "deleted": 0,
                "skipped": 0,
                "conflicts": 0,
                "success": False,
            }

        summary = {
            "instance_id": instance_id,
            "source_rules": 0,
            "full_sync_rules": 0,
            "created": 0,
            "deleted": 0,
            "skipped": 0,
            "conflicts": 0,
            "success": True,
        }

        associations = cls._list_enabled_rules_by_src_model(instance["model_id"])
        targets_by_model = cls._prepare_target_snapshots({instance["model_id"]: associations}, [instance])
        rule_ids = [association["model_asst_id"] for association, _rules in associations if association.get("model_asst_id")]
        edges_by_key = cls._edges_keyed_by_source_and_rule(cls._query_existing_edges_for_sources([instance.get("inst_uuid")], rule_ids))
        for association, rules in associations:
            item_summary = cls.reconcile_source_instance(
                instance,
                association,
                rules,
                target_instances=targets_by_model[association["dst_model_id"]],
                existing_edges=cls._prefetched_existing_edges(instance, association["model_asst_id"], edges_by_key),
            )
            summary["source_rules"] += 1
            summary["created"] += item_summary["created"]
            summary["deleted"] += item_summary["deleted"]
            summary["skipped"] += item_summary["skipped"]
            summary["conflicts"] += item_summary["conflicts"]

        incoming_rule_ids = cls._list_enabled_rule_ids_by_dst_model(instance["model_id"])
        if incoming_rule_ids:
            # 当前实例处于目标侧时，无法只靠单实例局部推导所有受影响源实例，因此退化为规则级全量收敛。
            schedule_rule_auto_relation_full_sync(incoming_rule_ids)
            summary["full_sync_rules"] = len(incoming_rule_ids)

        return summary

    @staticmethod
    def _pending_rule_row(model_asst_id: str):
        try:
            return AutoRelationPending.objects.filter(model_asst_id=model_asst_id).first()
        except Exception:
            return None

    @staticmethod
    def _query_instance_page(model_id: str, fields: list[str], cursor: int) -> list[dict]:
        conditions = [{"field": "model_id", "type": "str=", "value": model_id}]
        if cursor:
            conditions.append({"field": "id", "type": "id>", "value": cursor})
        with GraphClient() as ag:
            page, _ = ag.query_entity(
                INSTANCE,
                conditions,
                page={"skip": 0, "limit": AUTO_RELATION_BATCH_SIZE},
                fields=fields,
                include_count=False,
            )
        return page

    @classmethod
    def _targets_for_page(cls, association, rules, page, dst_fields, exact_only):
        dest_field = cls._single_exact_dest_field(rules) if exact_only else None
        if dest_field:
            values = []
            for source in page:
                for rule in rules:
                    for pair in rule.match_pairs:
                        if pair.dst_field_id != dest_field:
                            continue
                        value = source.get(pair.src_field_id)
                        if cls._is_empty_value(value) or value in values:
                            continue
                        values.append(value)
            return TargetSnapshot(cls._query_instances_by_values(association["dst_model_id"], dest_field, values, fields=dst_fields))
        tag_lookup = cls._exact_tag_lookup(rules) if exact_only else None
        if tag_lookup:
            tag_field, tag_keys = tag_lookup
            allowed_keys = set(tag_keys)
            encoded = []
            for source in page:
                for rule in rules:
                    for pair in rule.match_pairs:
                        if pair.dst_field_id != tag_field or pair.dst_tag_key not in allowed_keys:
                            continue
                        item = cls._encode_match_tag(pair.dst_tag_key, source.get(pair.src_field_id))
                        if not item or item in encoded:
                            continue
                        encoded.append(item)
            return TargetSnapshot(cls._query_instances_by_tag_values(association["dst_model_id"], tag_field, encoded, fields=dst_fields))
        return TargetSnapshot(cls._query_instances_by_model(association["dst_model_id"], fields=dst_fields))

    @classmethod
    def full_sync_rule(cls, model_asst_id: str) -> dict:
        association = model_association_info_search(model_asst_id)
        rule_set = parse_auto_relation_rule_set(association.get(AUTO_RELATION_RULE_FIELD)) if association else None
        enabled_rules = [rule for rule in (rule_set.rules if rule_set else []) if rule.enabled]
        summary = {
            "model_asst_id": model_asst_id,
            "mode": "cleanup",
            "source_instances": 0,
            "created": 0,
            "deleted": 0,
            "skipped": 0,
            "conflicts": 0,
            "success": True,
        }

        if not association or not enabled_rules:
            summary["deleted"] = cls.cleanup_auto_edges_by_rule(model_asst_id)
            return summary

        summary["mode"] = "full_sync"
        exact_only = all(pair.matching_rule == AUTO_RELATION_MATCHING_RULE_EXACT for rule in enabled_rules for pair in rule.match_pairs)
        row = cls._pending_rule_row(model_asst_id)
        phase = row.phase if row is not None else "delete"
        cursor = int(row.cursor_id or 0) if row is not None else 0
        started = time.monotonic()
        processed = 0
        src_fields = cls._matching_fields(enabled_rules, "src")
        dst_fields = cls._matching_fields(enabled_rules, "dst")
        target_claims: dict[int, int] | None = {} if cls._get_mapping(association) in {"1:n", "1:1"} else None
        dest_field = cls._single_exact_dest_field(enabled_rules) if exact_only else None
        tag_lookup = cls._exact_tag_lookup(enabled_rules) if exact_only else None
        cached_full_targets = None
        done = False
        while processed < AUTO_RELATION_SOURCE_BUDGET and time.monotonic() - started < AUTO_RELATION_ROUND_SECONDS:
            page = cls._query_instance_page(association["src_model_id"], src_fields, cursor)
            if not page:
                if phase == "delete":
                    phase = "create"
                    cursor = 0
                    if row is not None:
                        row.phase = phase
                        row.cursor_id = 0
                        row.save(update_fields=["phase", "cursor_id"])
                    continue
                done = True
                break
            if dest_field or tag_lookup:
                targets = cls._targets_for_page(association, enabled_rules, page, dst_fields, exact_only)
            else:
                if cached_full_targets is None:
                    cached_full_targets = TargetSnapshot(cls._query_instances_by_model(association["dst_model_id"], fields=dst_fields))
                targets = cached_full_targets
            edges_by_key = cls._edges_keyed_by_source_and_rule(
                cls._query_existing_edges_for_sources(
                    [source_instance.get("inst_uuid") for source_instance in page],
                    [model_asst_id],
                )
            )
            for source_instance in page:
                item_summary = cls.reconcile_source_instance(
                    source_instance,
                    association,
                    enabled_rules,
                    target_instances=targets,
                    target_claims=None if phase == "delete" else target_claims,
                    existing_edges=cls._prefetched_existing_edges(source_instance, model_asst_id, edges_by_key),
                    phase=phase,
                )
                summary["deleted"] += item_summary["deleted"]
                summary["created"] += item_summary["created"]
                summary["skipped"] += item_summary["skipped"]
                summary["conflicts"] += item_summary["conflicts"]
            processed += len(page)
            summary["source_instances"] += len(page)
            cursor = int(page[-1]["_id"])
            if row is not None:
                row.cursor_id = cursor
                row.phase = phase
                row.save(update_fields=["phase", "cursor_id"])
            if len(page) < AUTO_RELATION_BATCH_SIZE:
                if phase == "delete":
                    phase = "create"
                    cursor = 0
                    if row is not None:
                        row.phase = phase
                        row.cursor_id = 0
                        row.save(update_fields=["phase", "cursor_id"])
                    continue
                done = True
                break
        summary["done"] = done
        summary["phase"] = phase
        if done and row is not None:
            row.delete()
        return summary

    @classmethod
    def incoming_rule_ids(cls, instance_ids: list[int]) -> list[str]:
        normalized_ids = cls._normalize_instance_ids(instance_ids)
        if not normalized_ids:
            return []
        models = set()
        with GraphClient() as ag:
            for offset in range(0, len(normalized_ids), AUTO_RELATION_BATCH_SIZE):
                instances, _ = ag.query_entity(
                    INSTANCE,
                    [{"field": "id", "type": "id[]", "value": normalized_ids[offset : offset + AUTO_RELATION_BATCH_SIZE]}],
                    fields=["model_id"],
                    include_count=False,
                )
                models.update(instance["model_id"] for instance in instances)
        rule_ids: list[str] = []
        for model_id in sorted(models):
            for model_asst_id in cls._list_enabled_rule_ids_by_dst_model(model_id):
                if model_asst_id not in rule_ids:
                    rule_ids.append(model_asst_id)
        return rule_ids

    @classmethod
    def sync_incoming_for_instances(cls, instance_ids: list[int]) -> dict:
        rule_ids = cls.incoming_rule_ids(instance_ids)
        schedule_rule_auto_relation_full_sync(rule_ids)
        return {"rules": len(rule_ids), "success": True}
