"""CMDB 图写入的公共约束和逐行结果。连接、标识与存储格式留给各自驱动。"""

from apps.cmdb.services.unique_rule import raise_unique_rule_conflict_if_needed
from apps.core.exceptions.base_app_exception import BaseAppException


def validate_instance_fields(properties, attrs):
    from apps.cmdb.validators import FieldValidator

    errors = FieldValidator.validate_instance_data(properties, attrs)
    if errors:
        message = "; ".join(f"{error['field_name']}: {error['error']}" for error in errors)
        raise BaseAppException(f"字段校验失败: {message}", log=False)


class GraphWriteMixin:
    """保留逐行创建的顺序。每条成功写入的实体要立即参与下一条的唯一性校验。"""

    def _validate_new_entity(self, properties, check_attr_map, exist_items, attrs):
        if attrs:
            validate_instance_fields(properties, attrs)
        # 两个驱动对缺失和空值的唯一性约定不同，分别由 check_unique_attr 处理。
        self.check_unique_attr(properties, check_attr_map.get("is_only", {}), exist_items)
        self.check_unique_rules(
            [properties],
            check_attr_map.get("unique_rules", []),
            exist_items,
            check_attr_map.get("attrs_by_id", {}),
        )
        self.check_required_attr(properties, check_attr_map.get("is_required", {}))

    @staticmethod
    def check_unique_rules(
        items,
        unique_rules,
        exist_items,
        attrs_by_id,
        exclude_instance_ids=None,
    ):
        raise_unique_rule_conflict_if_needed(
            unique_rules=unique_rules,
            items=items,
            exist_items=exist_items,
            attrs_by_id=attrs_by_id,
            exclude_instance_ids=exclude_instance_ids,
        )

    def check_required_attr(self, item, check_attr_map, is_update=False):
        """校验必填属性"""
        missing = set()
        for attr in check_attr_map:
            if is_update and attr not in item:
                continue
            if not item.get(attr):
                missing.add(attr)
        if missing:
            raise BaseAppException("".join(f"{check_attr_map[attr]} is empty；" for attr in missing))

    def get_editable_attr(self, item, check_attr_map):
        """取可编辑属性"""
        return {k: v for k, v in item.items() if k in check_attr_map}

    def create_entity(
        self,
        label: str,
        properties: dict,
        check_attr_map: dict,
        exist_items: list,
        operator: str = None,
        attrs: list = None,
    ):
        return self._create_entity(label, properties, check_attr_map, exist_items, operator, attrs)

    def create_edge(
        self,
        label: str,
        a_id: int,
        a_label: str,
        b_id: int,
        b_label: str,
        properties: dict,
        check_asst_key: str,
    ):
        return self._create_edge(label, a_id, a_label, b_id, b_label, properties, check_asst_key)

    def batch_create_entity(
        self,
        label: str,
        properties_list: list,
        check_attr_map: dict,
        exist_items: list,
        operator: str = None,
        attrs: list = None,
    ):
        """批量创建实体"""
        results = []
        for index, properties in enumerate(properties_list):
            result = {}
            try:
                entity = self._create_entity(label, properties, check_attr_map, exist_items, operator, attrs)
                result.update(data=entity, success=True, message="")
                exist_items.append(entity)
            except Exception as e:
                message = f"article {index + 1} data, {e}"
                result.update(message=message, success=False, data=properties)
            results.append(result)
        return results

    def batch_create_edge(
        self,
        label: str,
        a_label: str,
        b_label: str,
        edge_list: list,
        check_asst_key: str,
    ):
        """批量创建边"""
        results = []
        for index, edge_info in enumerate(edge_list):
            result = {}
            try:
                a_id = edge_info["src_id"]
                b_id = edge_info["dst_id"]
                edge = self._create_edge(label, a_id, a_label, b_id, b_label, edge_info, check_asst_key)
                result.update(data=edge, success=True)
            except Exception as e:
                message = f"article {index + 1} data, {e}"
                result.update(message=message, success=False)
            results.append(result)
        return results
