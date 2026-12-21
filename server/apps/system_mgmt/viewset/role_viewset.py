from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from rest_framework.decorators import action
from rest_framework.exceptions import MethodNotAllowed

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.module_scope import can_assign_module_roles, is_module_builtin_role, role_list_sort_key, role_sort_key
from apps.core.utils.permission_cache import clear_users_permission_cache
from apps.core.utils.viewset_utils import LanguageViewSet
from apps.system_mgmt.models import Group, Menu, Role, User
from apps.system_mgmt.serializers.role_serializer import RoleSerializer
from apps.system_mgmt.services.platform_roles import can_assign_platform_identities
from apps.system_mgmt.services.role_manage import RoleManage
from apps.system_mgmt.utils.group_filter_mixin import get_unauthorized_group_ids
from apps.system_mgmt.utils.group_utils import GroupUtils
from apps.system_mgmt.utils.operation_log_utils import log_operation
from apps.system_mgmt.utils.viewset_utils import ViewSetUtils


class RoleViewSet(LanguageViewSet, ViewSetUtils):
    queryset = Role.objects.exclude(app="")
    serializer_class = RoleSerializer

    def create(self, request, *args, **kwargs):
        raise MethodNotAllowed(request.method)

    def update(self, request, *args, **kwargs):
        raise MethodNotAllowed(request.method)

    def partial_update(self, request, *args, **kwargs):
        raise MethodNotAllowed(request.method)

    def destroy(self, request, *args, **kwargs):
        raise MethodNotAllowed(request.method)

    @HasPermission("application_role-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("application_role-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    def _loader(self, request):
        return getattr(self, "loader", None) or LanguageLoader(
            app="system_mgmt", default_lang=getattr(getattr(request, "user", None), "locale", "en") or "en"
        )

    @staticmethod
    def _get_users_in_group_trees(group_ids):
        affected_group_ids = GroupUtils.get_group_with_descendants(group_ids)
        query = Q()
        for group_id in affected_group_ids:
            query |= Q(group_list__contains=[int(group_id)])
        return User.objects.filter(query)

    @classmethod
    def _get_users_affected_by_role(cls, role_id):
        role_group_ids = list(Group.objects.filter(roles__id=role_id).values_list("id", flat=True))
        query = Q(role_list__contains=[int(role_id)])
        if role_group_ids:
            affected_group_ids = GroupUtils.get_group_with_descendants(role_group_ids)
            for group_id in affected_group_ids:
                query |= Q(group_list__contains=[int(group_id)])
        return User.objects.filter(query).distinct()

    def _validate_group_scope_for_request(self, request, group_ids):
        unauthorized_group_ids = get_unauthorized_group_ids(request.user, group_ids)
        if unauthorized_group_ids:
            message = self._loader(request).get("error.no_permission_access_group")
            return JsonResponse({"result": False, "message": message}, status=403)
        return None

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-View")
    def search_role_list(self, request):
        client_id = request.data.get("client_id", [])
        if not isinstance(client_id, list):
            client_id = [client_id]
        data = list(Role.objects.filter(app__in=client_id).order_by("id").values("id", "name", "description"))
        data.sort(key=lambda row: role_list_sort_key(row["name"], row["id"]))
        return JsonResponse({"result": True, "data": data})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-View,user_group-View")
    def get_role_tree(self, request):
        client_list = list(request.data.get("client_list", []))
        return_data = []
        client_ids = [i["name"] for i in client_list]
        roles = Role.objects.filter(app__in=client_ids).values("id", "name", "app", "description")
        role_map = {}
        for i in roles:
            role_map.setdefault(i["app"], []).append(
                {
                    "id": i["id"],
                    "name": i["name"],
                    "description": i["description"],
                    "builtin": "module" if is_module_builtin_role(i["name"]) else "",
                }
            )
        for app_roles in role_map.values():
            app_roles.sort(key=lambda row: role_sort_key(row["name"]))
        for client_obj in client_list:
            app_role = role_map.get(client_obj["name"], [])
            return_data.append(
                {
                    "id": client_obj["id"],
                    "name": client_obj["name"],
                    "is_build_in": client_obj.get("is_build_in", True),
                    "display_name": client_obj.get("display_name", ""),
                    "children": app_role,
                }
            )
        return JsonResponse({"result": True, "data": return_data})

    @action(detail=False, methods=["GET"])
    @HasPermission("application_role-View")
    def search_role_users(self, request):
        search = request.GET.get("search", "")
        role_id = request.GET.get("role_id", "0")
        # 过滤用户数据
        queryset = (
            User.objects.filter(role_list__contains=int(role_id))
            .filter(Q(username__icontains=search) | Q(display_name__icontains=search) | Q(email__icontains=search))
            .order_by("-id")
        )
        data, total = self.search_by_page(queryset, request, User.display_fields())
        return JsonResponse({"result": True, "data": {"items": data, "count": total}})

    @action(detail=False, methods=["GET"])
    @HasPermission("application_role-View")
    def get_all_menus(self, request):
        client_id = request.GET.get("client_id")
        data = RoleManage().get_all_menus(client_id, is_superuser=True)
        return JsonResponse({"result": True, "data": data})

    @action(detail=False, methods=["GET"])
    @HasPermission("application_role-View")
    def get_role_menus(self, request):
        role_id = request.GET.get("role_id")
        menus = Role.objects.get(id=role_id).menu_list
        return_data = Menu.objects.filter(id__in=menus).values_list("name", flat=True)
        return JsonResponse({"result": True, "data": list(return_data)})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-Add")
    def create_role(self, request):
        role_obj = Role.objects.create(
            app=request.data.get("client_id"),
            name=request.data["name"],
            description=request.data.get("description"),
        )

        # 记录操作日志
        log_operation(
            request,
            "create",
            "system-manager",
            f"新增角色: {request.data['name']} (应用: {request.data.get('client_id')})",
            target_type="role",
            target_id=role_obj.id,
            target_name=role_obj.name,
            outcome="success",
        )

        return_data = {"id": role_obj.id, "name": role_obj.name, "description": role_obj.description}
        return JsonResponse({"result": True, "data": return_data})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-Delete")
    def delete_role(self, request):
        role_id = request.data.get("role_id")
        role_name = request.data.get("role_name")
        current = Role.objects.filter(id=role_id).only("name").first()
        if is_module_builtin_role(role_name) or (current is not None and is_module_builtin_role(current.name)):
            return JsonResponse({"result": False, "message": self._loader(request).get("error.module_role_locked")}, status=400)
        if role_name in ["admin", "normal"]:
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.cannot_delete_admin_normal_roles"),
                }
            )
        users = User.objects.filter(role_list__contains=int(role_id)).values_list("username", flat=True)
        if users:
            msg = "、".join([i["username"] for i in list(users)])
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.role_used_by_users").format(users=msg),
                }
            )
        affected_user_info = list(self._get_users_affected_by_role(role_id).values("username", "domain"))
        with transaction.atomic():
            Role.objects.filter(id=role_id).delete()
            if affected_user_info:
                clear_users_permission_cache(affected_user_info)

        # 记录操作日志
        log_operation(
            request,
            "delete",
            "system-manager",
            f"删除角色: {role_name}",
            target_type="role",
            target_id=role_id,
            target_name=role_name,
            outcome="success",
        )
        return JsonResponse({"result": True})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-Edit")
    def update_role(self, request):
        role_name = request.data.get("role_name")
        role_id = request.data.get("role_id")
        current = Role.objects.filter(id=role_id).only("name").first()
        if current is not None and is_module_builtin_role(current.name):
            return JsonResponse({"result": False, "message": self._loader(request).get("error.module_role_locked")}, status=400)
        affected_user_info = list(self._get_users_affected_by_role(role_id).values("username", "domain"))
        fields = {"name": role_name}
        # Absent description keeps the stored value so name-only rename still works.
        if "description" in request.data:
            fields["description"] = request.data.get("description")
        with transaction.atomic():
            Role.objects.filter(id=role_id).update(**fields)
            if affected_user_info:
                clear_users_permission_cache(affected_user_info)

        # 记录操作日志
        log_operation(
            request,
            "update",
            "system-manager",
            f"更新角色名称: {role_name}",
            target_type="role",
            target_id=role_id,
            target_name=role_name,
            outcome="success",
        )
        return JsonResponse({"result": True})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-Add user")
    def add_user(self, request):
        role_id = request.data.get("role_id")
        user_ids = request.data.get("user_ids")
        is_superuser = request.data.get("is_superuser") or False
        if is_superuser:
            if not can_assign_platform_identities(request.user):
                return JsonResponse(
                    {"result": False, "message": self._loader(request).get("error.platform_identity_grant_forbidden")},
                    status=403,
                )
            role_id = Role.objects.get(name="admin", app="").id
            role_name = "超级管理员"
        else:
            role = Role.objects.get(id=role_id)
            role_name = role.name
            if is_module_builtin_role(role.name) and not can_assign_module_roles(request.user):
                return JsonResponse(
                    {"result": False, "message": self._loader(request).get("error.module_role_grant_forbidden")},
                    status=403,
                )
            if is_module_builtin_role(role.name):
                platform_role_ids = set(
                    Role.objects.filter(name__in=["admin", "auditor"], app__in=["", "system-manager"]).values_list("id", flat=True)
                )
                blocked = [user.username for user in User.objects.filter(id__in=user_ids) if platform_role_ids.intersection(user.role_list or [])]
                if blocked:
                    return JsonResponse(
                        {"result": False, "message": self._loader(request).get("error.platform_identity_cannot_take_module_role")},
                        status=400,
                    )

        user_list = User.objects.filter(id__in=user_ids)
        usernames = []
        affected_users = []
        for i in user_list:
            if role_id not in i.role_list:
                i.role_list.append(int(role_id))
                usernames.append(i.username)
                affected_users.append({"username": i.username, "domain": i.domain})
        with transaction.atomic():
            User.objects.bulk_update(user_list, ["role_list"], batch_size=100)
            if affected_users:
                clear_users_permission_cache(affected_users)

        # 记录操作日志
        if is_superuser:
            log_operation(
                request,
                "create",
                "system-manager",
                f"新增超级管理员: {', '.join(usernames)}",
                target_type="role",
                target_id=role_id,
                target_name=role_name,
                outcome="success",
            )
        else:
            log_operation(
                request,
                "create",
                "system-manager",
                f"添加用户到角色 {role_name}: {', '.join(usernames)}",
                target_type="role",
                target_id=role_id,
                target_name=role_name,
                outcome="success",
            )
        return JsonResponse({"result": True})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-Remove user")
    def delete_user(self, request):
        pk = int(request.data.get("role_id") or 0)
        user_ids = request.data.get("user_ids")
        is_superuser = request.data.get("is_superuser") or False
        if is_superuser:
            if not can_assign_platform_identities(request.user):
                return JsonResponse(
                    {"result": False, "message": self._loader(request).get("error.platform_identity_grant_forbidden")},
                    status=403,
                )
            pk = Role.objects.get(name="admin", app="").id
            role_name = "超级管理员"
        else:
            role_name = Role.objects.get(id=pk).name
            if is_module_builtin_role(role_name) and not can_assign_module_roles(request.user):
                return JsonResponse(
                    {"result": False, "message": self._loader(request).get("error.module_role_grant_forbidden")},
                    status=403,
                )

        user_list = User.objects.filter(id__in=user_ids)
        usernames = []
        affected_users = []
        for i in user_list:
            if pk in i.role_list:
                i.role_list.remove(pk)
                usernames.append(i.username)
                affected_users.append({"username": i.username, "domain": i.domain})
        with transaction.atomic():
            User.objects.bulk_update(user_list, ["role_list"], batch_size=100)
            if affected_users:
                clear_users_permission_cache(affected_users)

        # 记录操作日志
        if is_superuser:
            log_operation(
                request,
                "delete",
                "system-manager",
                f"删除超级管理员: {', '.join(usernames)}",
                target_type="role",
                target_id=pk,
                target_name=role_name,
                outcome="success",
            )
        else:
            log_operation(
                request,
                "delete",
                "system-manager",
                f"从角色 {role_name} 移除用户: {', '.join(usernames)}",
                target_type="role",
                target_id=pk,
                target_name=role_name,
                outcome="success",
            )
        return JsonResponse({"result": True})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-Edit Permission")
    def set_role_menus(self, request):
        params = request.data
        role_id = params.get("role_id")
        menus = params.get("menus")
        role_obj = Role.objects.get(id=role_id)
        if is_module_builtin_role(role_obj.name):
            return JsonResponse({"result": False, "message": self._loader(request).get("error.module_role_locked")}, status=400)
        menu_ids = Menu.objects.filter(app=role_obj.app, name__in=menus).values_list("id", flat=True)
        with transaction.atomic():
            role_obj.menu_list = list(menu_ids)
            role_obj.save()

            affected_users = list(self._get_users_affected_by_role(role_id).values("id", "username", "domain"))
            menu_cache_keys = [f"menus-user:{user['id']}" for user in affected_users]
            if menu_cache_keys:
                transaction.on_commit(lambda: cache.delete_many(menu_cache_keys), robust=True)
            if affected_users:
                clear_users_permission_cache(affected_users)

        # 记录操作日志
        log_operation(
            request,
            "update",
            "system-manager",
            f"设置角色权限: {role_obj.name} (共{len(menus)}个菜单)",
            target_type="role",
            target_id=role_id,
            target_name=role_obj.name,
            outcome="success",
        )
        return JsonResponse({"result": True})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-Edit")
    def batch_assign_group_roles(self, request):
        """
        批量为组织分配角色
        """
        group_ids = request.data.get("group_ids", [])
        role_id = request.data.get("role_id")

        if not group_ids or not role_id:
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.group_ids_role_id_required"),
                }
            )

        # 验证组织是否存在（仅活动组织；归档与不存在同一错误）
        groups = GroupUtils.active_queryset(id__in=group_ids)
        if len(groups) != len(group_ids):
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.some_groups_not_exist"),
                }
            )
        group_scope_error = self._validate_group_scope_for_request(request, group_ids)
        if group_scope_error:
            return group_scope_error

        # 验证角色是否存在
        try:
            role = Role.objects.get(id=role_id)
        except Role.DoesNotExist:
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.some_roles_not_exist"),
                }
            )
        if is_module_builtin_role(role.name):
            return JsonResponse({"result": False, "message": self._loader(request).get("error.module_role_locked")}, status=400)

        with transaction.atomic():
            # 使用ManyToMany关系批量分配角色（从角色侧批量添加，避免N+1）
            role.group_set.add(*groups)

            affected_users = list(self._get_users_in_group_trees(group_ids).values("username", "domain"))
            if affected_users:
                clear_users_permission_cache(affected_users)

        # 记录操作日志
        group_names = list(groups.values_list("name", flat=True))
        log_operation(
            request,
            "create",
            "system-manager",
            f"添加组织到角色 {role.name}: {', '.join(group_names)}",
            target_type="role",
            target_id=role.id,
            target_name=role.name,
            outcome="success",
        )

        return JsonResponse({"result": True})

    @action(detail=False, methods=["POST"])
    @HasPermission("application_role-Edit")
    def revoke_group_roles(self, request):
        """
        回收组织的角色
        """
        group_ids = request.data.get("group_ids", [])
        role_id = request.data.get("role_id")

        if not group_ids or not role_id:
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.group_ids_role_id_required"),
                }
            )

        # 验证组织是否存在（仅活动组织；归档与不存在同一错误）
        groups = GroupUtils.active_queryset(id__in=group_ids)
        if len(groups) != len(group_ids):
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.some_groups_not_exist"),
                }
            )
        group_scope_error = self._validate_group_scope_for_request(request, group_ids)
        if group_scope_error:
            return group_scope_error

        # 验证角色是否存在
        try:
            role = Role.objects.get(id=role_id)
        except Role.DoesNotExist:
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.some_roles_not_exist"),
                }
            )

        with transaction.atomic():
            # 使用ManyToMany关系批量回收角色（从角色侧批量移除，避免N+1）
            role.group_set.remove(*groups)

            affected_users = list(self._get_users_in_group_trees(group_ids).values("username", "domain"))
            if affected_users:
                clear_users_permission_cache(affected_users)

        # 记录操作日志
        group_names = list(groups.values_list("name", flat=True))
        log_operation(
            request,
            "delete",
            "system-manager",
            f"从角色 {role.name} 移除组织: {', '.join(group_names)}",
            target_type="role",
            target_id=role.id,
            target_name=role.name,
            outcome="success",
        )

        return JsonResponse({"result": True})

    @action(detail=False, methods=["GET"])
    @HasPermission("user_group-View")
    def get_role_groups(self, request):
        """
        查询指定角色下的组织列表，支持分页和组名筛选
        """
        role_id = request.GET.get("role_id")
        search = request.GET.get("search", "")
        if not role_id:
            return JsonResponse({"result": False, "message": self.loader.get("error.role_id_required")})

        # 验证角色是否存在
        try:
            role = Role.objects.get(id=role_id)
        except Role.DoesNotExist:
            return JsonResponse(
                {
                    "result": False,
                    "message": self.loader.get("error.some_roles_not_exist"),
                }
            )
        # 获取拥有该角色的活动组织，支持按组名筛选
        queryset = role.group_set.filter(is_delete=False)
        if search:
            queryset = queryset.filter(Q(name__icontains=search) | Q(display_name__icontains=search))

        queryset = queryset.order_by("-id")

        # 使用分页功能
        data, total = self.search_by_page(queryset, request, ["id", "name", "parent_id"])

        return JsonResponse({"result": True, "data": {"items": data, "count": total}})

    @action(detail=False, methods=["POST"])
    @HasPermission("user_group-Edit User")
    def get_groups_roles(self, request):
        """
        查询一批组织的角色列表（去重）
        """
        group_ids = request.data.get("group_ids", [])

        if not isinstance(group_ids, list):
            return JsonResponse({"result": False, "message": self._loader(request).get("error.group_ids_must_be_list")})

        if not group_ids:
            return JsonResponse({"result": True, "data": []})

        # 查询这批组织的所有角色,去重
        roles = Role.objects.filter(group__id__in=group_ids).distinct().values("id", "name", "app").order_by("id")

        return JsonResponse({"result": True, "data": list(roles)})
