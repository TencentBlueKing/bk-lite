from django.http import JsonResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action

from apps.console_mgmt.i18n import console_message
from apps.console_mgmt.models import UserAppSet
from apps.console_mgmt.serializers import UserAppSetSerializer
from apps.console_mgmt.serializers.user_app_set import AppConfigItemSerializer
from apps.core.utils.builtin_app_i18n import translate_builtin_app_display_name
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.web_utils import json_failure, json_success
from apps.rpc.system_mgmt import SystemMgmt


def _coerce_app_id(raw):
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            return int(text, 10)
        except ValueError:
            return None
    return None


def _saved_app_ids(app_config_list):
    if not isinstance(app_config_list, list):
        return []
    ids = []
    seen = set()
    for item in app_config_list:
        if isinstance(item, dict):
            app_id = _coerce_app_id(item.get("id"))
        else:
            app_id = _coerce_app_id(item)
        if app_id is None or app_id in seen:
            continue
        seen.add(app_id)
        ids.append(app_id)
    return ids


def _filter_clients_by_license(clients):
    try:
        mod = __import__("apps.core.enterprise.license_filter", fromlist=["filter_clients_by_license"])
        return mod.filter_clients_by_license(clients)
    except (ImportError, ModuleNotFoundError):
        return clients


def _hydrate_saved_apps(saved_ids, visible_apps, locale):
    by_id = {}
    for app in visible_apps:
        app_id = _coerce_app_id(app.get("id") if isinstance(app, dict) else None)
        if app_id is None:
            continue
        by_id[app_id] = app

    loader = LanguageLoader(app="core", default_lang=locale)
    cards = []
    for app_id in saved_ids:
        app = by_id.get(app_id)
        if app is None:
            continue
        card = dict(app)
        if card.get("is_build_in"):
            translate_builtin_app_display_name(card, loader)
            app_name = card.get("name")
            if app_name:
                translated = loader.get(f"app.{app_name}")
                if translated:
                    card["description"] = translated
            translated_tags = []
            for tag in card.get("tags") or []:
                translated_tag = loader.get(tag)
                translated_tags.append(translated_tag if translated_tag else tag)
            card["tags"] = translated_tags
        card["index"] = len(cards)
        cards.append(card)
    return cards


class UserAppSetViewSet(viewsets.ModelViewSet):
    """用户应用配置集视图集"""

    serializer_class = UserAppSetSerializer
    queryset = UserAppSet.objects.all()
    http_method_names = ["get", "post"]

    def list(self, request, *args, **kwargs):
        """禁用列表接口"""
        return json_failure(
            console_message(request, "error.use_current_user_apps", "请使用 current_user_apps 接口获取用户应用配置"),
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def create(self, request, *args, **kwargs):
        """禁用创建接口"""
        return json_failure(
            console_message(request, "error.use_configure_user_apps", "请使用 configure_user_apps 接口配置用户应用"),
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    # 保留标准路由及其 405，读写分别指向当前用户应用和配置入口。
    retrieve = list
    update = partial_update = create

    def destroy(self, request, *args, **kwargs):
        """禁用删除接口"""
        return json_failure(console_message(request, "error.delete_user_apps_unsupported", "不支持删除用户应用配置"), status=status.HTTP_405_METHOD_NOT_ALLOWED)

    def get_queryset(self):
        """获取用户应用配置集列表"""
        queryset = super().get_queryset()

        # 支持按用户名过滤
        username = self.request.query_params.get("username")
        if username:
            queryset = queryset.filter(username=username)

        # 支持按域名过滤
        domain = self.request.query_params.get("domain")
        if domain:
            queryset = queryset.filter(domain=domain)

        return queryset

    @action(methods=["get"], detail=False)
    def current_user_apps(self, request):
        """获取当前用户的应用配置"""
        username = request.user.username
        domain = getattr(request.user, "domain", "domain.com")

        user_app_set = UserAppSet.objects.filter(username=username, domain=domain).first()
        if not user_app_set:
            return json_success([])

        saved_ids = _saved_app_ids(user_app_set.app_config_list)
        if not saved_ids:
            return json_success([])

        if not username:
            return json_failure("User not found")

        return_data = SystemMgmt().get_client("", username, domain)
        if not return_data.get("result"):
            return json_failure(return_data.get("message") or "failed")

        visible_apps = return_data.get("data") or []
        if visible_apps:
            visible_apps = _filter_clients_by_license(visible_apps)

        locale = getattr(request.user, "locale", "en")
        cards = _hydrate_saved_apps(saved_ids, visible_apps, locale)
        return json_success(cards)

    @action(methods=["post"], detail=False)
    def configure_user_apps(self, request):
        """配置当前用户的应用配置"""
        username = request.user.username
        domain = getattr(request.user, "domain", "domain.com")
        app_config_list = request.data.get("app_config_list")

        if app_config_list is None:
            return json_failure("app_config_list is required", status=status.HTTP_400_BAD_REQUEST)

        item_serializer = AppConfigItemSerializer(data=app_config_list, many=True)
        if not item_serializer.is_valid():
            return json_failure(item_serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        saved_ids = []
        seen = set()
        for item in item_serializer.validated_data:
            app_id = item["id"]
            if app_id in seen:
                continue
            seen.add(app_id)
            saved_ids.append(app_id)

        UserAppSet.objects.update_or_create(
            username=username,
            domain=domain,
            defaults={"app_config_list": saved_ids},
        )

        return JsonResponse({"result": True})
