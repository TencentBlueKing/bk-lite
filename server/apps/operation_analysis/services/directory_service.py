# -- coding: utf-8 --
# @File: directory_service.py
# @Time: 2025/11/3 16:22
# @Author: windyzhao
from rest_framework.exceptions import ValidationError

from apps.core.utils.team_utils import get_current_team
from apps.operation_analysis.constants.constants import PERMISSION_DATASOURCE, PERMISSION_DIRECTORY
from apps.operation_analysis.filters.base_filters import GroupPermissionMixin
from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
from apps.operation_analysis.models.models import Directory
from apps.operation_analysis.services.builtin_i18n import overlay_canvas_payload, overlay_datasource_payload, overlay_directory_payload
from apps.operation_analysis.services.canvas.registry import CANVAS_TYPE_REGISTRY
from apps.operation_analysis.services.data_permission import filter_canvas_queryset, instance_permissions, user_has_unrestricted_canvas_scope
from apps.operation_analysis.services.node_tree import TreeNodeBuilder
from apps.operation_analysis.services.user_messages import oa_message


def _get_visible_canvas_queryset(meta, directories, current_team, group_ids, request=None):
    """画布可见性：组织归属后再按实例规则 ∪ 整组织授权收缩。"""
    base = meta.model.objects.filter(directory__in=directories)
    queryset = GroupPermissionMixin.apply_group_filter(base, current_team, group_ids=group_ids).order_by("id")
    if request is None:
        return queryset
    return filter_canvas_queryset(request, queryset, meta.permission_key).order_by("id")


def directory_tree_scope(request):
    """当前组织范围。include_children=1 时与目录树一样改用子组织列表。"""

    try:
        current_team = int(get_current_team(request))
    except (TypeError, ValueError):
        raise ValidationError({"detail": oa_message("messages.current_team_cookie_invalid", "current_team cookie 缺失或格式错误，请重新登录或刷新页面")})
    group_ids = [current_team]
    if request.COOKIES.get("include_children", "0") == "1":
        from apps.core.utils.viewset_utils import GenericViewSetFun

        group_tree = getattr(request.user, "group_tree", [])
        child_ids = GenericViewSetFun.extract_child_group_ids(group_tree, current_team)
        if child_ids:
            group_ids = child_ids
    return current_team, group_ids


def visible_directory_queryset(request):
    """目录树里会出现的启用目录。"""

    current_team, group_ids = directory_tree_scope(request)
    directories = GroupPermissionMixin.apply_group_filter(Directory.objects.filter(is_active=True), current_team, group_ids=group_ids).order_by("id")
    return directories, current_team, group_ids


def visible_canvas_queryset(request, object_type):
    """目录树里会出现的画布。父目录必须启用，并且目录和画布都在当前组织范围内。"""

    directories, current_team, group_ids = visible_directory_queryset(request)
    meta = CANVAS_TYPE_REGISTRY[object_type]
    return _get_visible_canvas_queryset(meta, directories, current_team, group_ids, request=request)


def _prune_restricted_directory_tree(nodes):
    kept = []
    for node in nodes or []:
        children = _prune_restricted_directory_tree(node.get("children") or [])
        node = dict(node)
        node["children"] = children
        if node.get("type") == "directory" and not children:
            continue
        kept.append(node)
    return kept


class DictDirectoryService:
    """目录服务类"""

    @staticmethod
    def get_dict_trees(request):
        """
        获取目录树形结构,目录和仪表盘统一作为树节点
        """
        directories, current_team, group_ids = visible_directory_queryset(request)

        canvas_queryset_map = {
            object_type: _get_visible_canvas_queryset(meta, directories, current_team, group_ids, request=request)
            for object_type, meta in CANVAS_TYPE_REGISTRY.items()
        }

        language = getattr(getattr(request, "user", None), "locale", None)

        all_nodes = {}

        directory_nodes, parent_children_map = TreeNodeBuilder.get_directory_nodes(directories, language=language)
        all_nodes.update(directory_nodes)

        for object_type, instances in canvas_queryset_map.items():
            permission_key = CANVAS_TYPE_REGISTRY[object_type].permission_key
            all_nodes.update(
                TreeNodeBuilder.get_canvas_nodes(
                    instances,
                    parent_children_map,
                    object_type,
                    language=language,
                    permissions_for=lambda instance, key=permission_key: instance_permissions(request, instance, key),
                )
            )

        def sort_node_key(node_key):
            node = all_nodes[node_key]
            return (node.get("_sort_created_at"), node.get("_sort_id", 0))

        for parent_key, child_keys in parent_children_map.items():
            parent_children_map[parent_key] = sorted(child_keys, key=sort_node_key)

        def build_tree_recursive(node_key):
            """递归构建子树"""
            node = dict(all_nodes[node_key])
            child_keys = parent_children_map.get(node_key, [])

            if child_keys:
                node["children"] = [build_tree_recursive(child_key) for child_key in child_keys]
            else:
                node["children"] = []

            node.pop("_sort_created_at", None)
            node.pop("_sort_id", None)
            return node

        root_keys = parent_children_map.get(None, [])
        data = [build_tree_recursive(root_key) for root_key in root_keys]
        if not user_has_unrestricted_canvas_scope(request):
            data = _prune_restricted_directory_tree(data)
        return data

    @staticmethod
    def get_operation_analysis_module_data(module, child_module, page, page_size, group_id):
        if module == PERMISSION_DIRECTORY:
            return DictDirectoryService.get_directory_modules_data(child_module, page, page_size, group_id)
        elif module == PERMISSION_DATASOURCE:
            return DictDirectoryService.get_datasource_modules_data(page, page_size, group_id)
        else:
            return []

    @staticmethod
    def get_directory_modules_data(child_module, page, page_size, group_id):
        """
        根据目录ID获取目录信息
        :param child_module: 子模块名称
        :param page: 页码
        :param page_size: 每页大小
        :param group_id: 组ID
        :return: 目录信息列表
        """
        model_map = {key: meta.model for key, meta in CANVAS_TYPE_REGISTRY.items()}
        model_class = model_map.get(child_module)
        if not model_class:
            return {"count": 0, "items": []}

        result = []
        queryset = model_class.objects.select_related("directory")
        filter_queryset = GroupPermissionMixin.apply_group_filter(queryset, group_id)
        queryset_count = filter_queryset.count()
        instances = filter_queryset[(page - 1) * page_size : page * page_size]
        for instance in instances:
            payload = {"name": instance.name, "desc": getattr(instance, "desc", "") or ""}
            overlay_canvas_payload(payload, instance, None)
            directory_name = instance.directory.name if instance.directory else ""
            if instance.directory:
                directory_payload = {"name": directory_name}
                overlay_directory_payload(directory_payload, instance.directory, None)
                directory_name = directory_payload["name"]
            display_name = payload["name"]
            result.append({"id": instance.id, "name": f"【{directory_name}】{display_name}" if instance.directory else display_name})

        return {"count": queryset_count, "items": result}

    @staticmethod
    def get_datasource_modules_data(page, page_size, group_id):
        """
        根据数据源ID获取数据源信息
        :param page: 页码
        :param page_size: 每页大小
        :param group_id: 组ID
        :return: 数据源信息列表
        """
        queryset = DataSourceAPIModel.objects.all()
        data_sources = GroupPermissionMixin.apply_group_filter(queryset, group_id)
        queryset_count = data_sources.count()
        page_items = list(data_sources[(page - 1) * page_size : page * page_size])
        items = []
        for instance in page_items:
            payload = {"name": instance.name, "desc": instance.desc or ""}
            overlay_datasource_payload(payload, instance, None)
            items.append({"id": instance.id, "name": payload["name"]})
        return {"count": queryset_count, "items": items}
