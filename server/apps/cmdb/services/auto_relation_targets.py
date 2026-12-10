"""一次对账内共享的目标快照和精确匹配索引，不跨任务缓存。"""
from itertools import chain

from apps.cmdb.services.auto_relation_rule import (
    AUTO_RELATION_MATCHING_RULE_EXACT,
    AUTO_RELATION_MATCHING_RULE_IEXACT,
    normalize_auto_relation_tag_key,
)
from apps.cmdb.validators.field_validator import split_collected_tag


def tag_values_for_key(tag_field, tag_key: str) -> list[str]:
    """从编码后的 tag 列表取出指定 key 的非空值，供匹配与快照索引复用。"""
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


class TargetSnapshot:
    def __init__(self, instances):
        self.instances = instances
        self.by_id = {instance["_id"]: instance for instance in instances}
        self._indexes = {}

    def candidates(self, source, rule):
        # 先用一个可索引条件缩小候选集；调用方仍校验全部条件，保留 AND/OR 语义。
        for pair in rule.match_pairs:
            if pair.matching_rule not in {AUTO_RELATION_MATCHING_RULE_EXACT, AUTO_RELATION_MATCHING_RULE_IEXACT}:
                continue
            value = source.get(pair.src_field_id)
            key = self._key(value, pair.matching_rule)
            try:
                hash(key)
            except TypeError:
                continue
            if pair.dst_tag_key:
                index_id = (pair.dst_field_id, pair.matching_rule, pair.dst_tag_key)
            else:
                index_id = (pair.dst_field_id, pair.matching_rule)
            if index_id not in self._indexes:
                index, unhashable = {}, []
                if pair.dst_tag_key:
                    for target in self.instances:
                        for extracted in tag_values_for_key(target.get(pair.dst_field_id), pair.dst_tag_key):
                            target_key = self._key(extracted, pair.matching_rule)
                            try:
                                index.setdefault(target_key, []).append(target)
                            except TypeError:
                                unhashable.append(target)
                else:
                    for target in self.instances:
                        target_key = self._key(target.get(pair.dst_field_id), pair.matching_rule)
                        try:
                            index.setdefault(target_key, []).append(target)
                        except TypeError:
                            unhashable.append(target)
                self._indexes[index_id] = index, unhashable
            index, unhashable = self._indexes[index_id]
            return chain(index.get(key, ()), unhashable)
        return self.instances

    @staticmethod
    def _key(value, matching_rule):
        if matching_rule == AUTO_RELATION_MATCHING_RULE_IEXACT and value is not None:
            return str(value).strip().lower()
        return value
