from django.db.models import Q
from django.http import JsonResponse
from django_filters import filters
from django_filters.rest_framework import FilterSet
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.viewset_utils import GenericViewSetFun
from apps.system_mgmt.models import Channel, ChannelChoices, IMAccountAssociation, NotificationTag, User
from apps.system_mgmt.models.im_account_association import IMAccountAssociationStatusChoices
from apps.system_mgmt.providers.pack_i18n import localize_public_manifest, request_locale
from apps.system_mgmt.providers.registry import get_provider_registry
from apps.system_mgmt.serializers import ChannelSerializer
from apps.system_mgmt.services.cloud_notify.delivery import send_cloud_notification
from apps.system_mgmt.services.group_channel_mention import mentions_for_group_channel, provider_for_group_channel
from apps.system_mgmt.services.notification_channel_pack import (
    is_loaded_notification_channel,
    notification_capability,
    notification_manifest,
    send_loaded_notification_channel,
)
from apps.system_mgmt.utils.channel_utils import (
    send_by_custom_webhook,
    send_by_dingtalk_bot,
    send_by_feishu_bot,
    send_by_teams_bot,
    send_by_wecom_bot,
    send_email,
)
from apps.system_mgmt.utils.network_whitelist_error import NETWORK_WHITELIST_REQUIRED, build_network_whitelist_error_payload
from apps.system_mgmt.utils.operation_log_utils import log_operation

_TAG_CATALOG_PAGE_SIZE_DEFAULT = 200
_TAG_CATALOG_PAGE_SIZE_MAX = 500


class ChannelFilter(FilterSet):
    name = filters.CharFilter(field_name="name", lookup_expr="icontains")
    channel_type = filters.CharFilter(field_name="channel_type", lookup_expr="exact")


class ChannelViewSet(viewsets.ModelViewSet, GenericViewSetFun):
    """渠道 ViewSet - 禁用未使用的 partial_update 接口

    权限校验：
    - 所有接口需要对应的 HasPermission 装饰器
    - list/retrieve/update/destroy/update_settings 需要校验用户对 Channel.team 的访问权限
    """

    queryset = Channel.objects.select_related("account_association").prefetch_related("tags").order_by("id")
    serializer_class = ChannelSerializer
    filterset_class = ChannelFilter
    # 仅允许 GET (list, retrieve), POST (create, actions), PUT (update), DELETE (destroy)
    # 禁用 PATCH (partial_update)
    http_method_names = ["get", "post", "put", "delete", "options"]

    def _get_loader(self, request):
        """获取语言加载器"""
        locale = getattr(request.user, "locale", "en") if hasattr(request, "user") else "en"
        return LanguageLoader(app="system_mgmt", default_lang=locale)

    def _get_user_group_ids(self, user):
        """获取用户有权限的组ID集合"""
        if getattr(user, "is_superuser", False):
            return None  # superuser 返回 None 表示有权限访问所有组
        group_ids = set()
        for group in getattr(user, "group_list", []) or []:
            group_id = group.get("id") if isinstance(group, dict) else group
            try:
                group_ids.add(int(group_id))
            except (TypeError, ValueError):
                continue
        return group_ids

    def _parse_team_ids(self, team):
        """将 team 解析为 int ID 列表，返回 (ids, has_invalid_value)。"""
        if team is None:
            return [], False
        if isinstance(team, (int, str)):
            team = [team]
        if not isinstance(team, (list, tuple, set)):
            return [], True

        team_ids = []
        for team_id in team:
            try:
                team_ids.append(int(team_id))
            except (TypeError, ValueError):
                return [], True
        return team_ids, False

    def _validate_request_team_permission(self, request, require_team=False):
        """校验本次请求写入的 team 是否完全在用户组织范围内。"""
        if getattr(request.user, "is_superuser", False):
            return True, None

        has_team = "team" in request.data
        if not has_team and not require_team:
            return True, None

        requested_team_ids, has_invalid_team = self._parse_team_ids(request.data.get("team"))
        if has_invalid_team or not requested_team_ids:
            loader = self._get_loader(request)
            message = loader.get("error.channel_team_required", "请选择渠道所属组织")
            return False, JsonResponse({"result": False, "message": message}, status=400)

        user_group_ids = self._get_user_group_ids(request.user)
        if set(requested_team_ids) - user_group_ids:
            loader = self._get_loader(request)
            message = loader.get("error.no_permission_access_channel", "无权访问该渠道")
            return False, JsonResponse({"result": False, "message": message}, status=403)

        return True, None

    def _reject_if_opspilot_managed(self, request, channel):
        """OpsPilot 工作流自动托管的 NATS 通道禁止编辑/删除（防 API 绕过前端）。"""
        config = channel.config or {}
        if channel.channel_type == ChannelChoices.NATS and config.get("source") == "workflow":
            loader = self._get_loader(request)
            return JsonResponse({"result": False, "message": loader.get("error.workflow_channel_readonly")}, status=403)
        if channel.channel_type == ChannelChoices.NATS and config.get("source") == "opspilot":
            loader = self._get_loader(request)
            message = loader.get(
                "error.opspilot_channel_readonly",
                "OpsPilot 工作流自动创建的通道不可编辑或删除",
            )
            return JsonResponse({"result": False, "message": message}, status=403)
        return None

    def _validate_channel_permission(self, request, channel):
        """校验用户是否有权限访问指定渠道

        Args:
            request: 请求对象
            channel: Channel 实例

        Returns:
            tuple: (is_valid, error_response)
        """
        if getattr(request.user, "is_superuser", False):
            return True, None

        user_group_ids = self._get_user_group_ids(request.user)
        channel_team_ids, has_invalid_team = self._parse_team_ids(channel.team)

        # 检查渠道的 team 是否与用户的组有交集
        if has_invalid_team or not user_group_ids.intersection(channel_team_ids):
            loader = self._get_loader(request)
            message = loader.get("error.no_permission_access_channel", "无权访问该渠道")
            return False, JsonResponse({"result": False, "message": message}, status=403)
        return True, None

    def _filter_by_accessible_teams(self, queryset, user):
        """按用户有权限的组筛选渠道

        Args:
            queryset: 原始查询集
            user: 当前用户对象

        Returns:
            QuerySet: 筛选后的查询集
        """
        if getattr(user, "is_superuser", False):
            return queryset

        user_group_ids = self._get_user_group_ids(user)
        if not user_group_ids:
            return queryset.none()

        # 构建查询条件：team 与用户有权限的组有交集
        query = Q()
        for group_id in user_group_ids:
            query |= Q(team__contains=group_id)
        return queryset.filter(query)

    def _tag_catalog_page(self, request):
        loader = self._get_loader(request)
        message = loader.get("error.invalid_page", "page and page_size must be positive integers")
        try:
            page = int(request.GET.get("page", 1))
            raw_page_size = request.GET.get("page_size", _TAG_CATALOG_PAGE_SIZE_DEFAULT)
            page_size = int(raw_page_size)
        except (TypeError, ValueError):
            return None, None, JsonResponse({"result": False, "message": message}, status=400)
        if page < 1 or page_size < 1:
            return None, None, JsonResponse({"result": False, "message": message}, status=400)
        return page, min(page_size, _TAG_CATALOG_PAGE_SIZE_MAX), None

    @action(methods=["GET"], detail=False, url_path="tag_catalog")
    @HasPermission("channel_list-View")
    def tag_catalog(self, request):
        page, page_size, error = self._tag_catalog_page(request)
        if error is not None:
            return error
        queryset = NotificationTag.objects.order_by("id")
        count = queryset.count()
        start = (page - 1) * page_size
        tags = queryset[start : start + page_size]
        return Response(
            {
                "count": count,
                "page": page,
                "page_size": page_size,
                "results": [{"key": tag.key, "value": tag.value} for tag in tags],
            }
        )

    @HasPermission("channel_list-View")
    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        # 按用户有权限的组筛选
        queryset = self._filter_by_accessible_teams(queryset, request.user)

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(methods=["GET"], detail=False, url_path="notification_channel_packs")
    @HasPermission("channel_list-View")
    def notification_channel_packs(self, request, *args, **kwargs):
        locale = request_locale(request)
        items = []
        for manifest in get_provider_registry().list():
            capability = manifest.get_capability("notification_channel")
            if capability is None:
                continue
            public = localize_public_manifest(manifest, locale)
            items.append(
                {
                    "key": public["key"],
                    "name": public["name"],
                    "description": public["description"],
                    "delivery": capability.delivery,
                    "parameter_mode": capability.parameter_mode,
                    "instance_template": public["instance_template"],
                }
            )
        return Response(items)

    @HasPermission("channel_list-View")
    def retrieve(self, request, *args, **kwargs):
        obj = self.get_object()
        # 校验用户是否有权限访问该渠道
        is_valid, error_response = self._validate_channel_permission(request, obj)
        if not is_valid:
            return error_response
        serializer = self.get_serializer(obj)
        return Response(serializer.data)

    @HasPermission("channel_list-Add")
    def create(self, request, *args, **kwargs):
        is_valid, error_response = self._validate_request_team_permission(request, require_team=True)
        if not is_valid:
            return error_response

        response = super().create(request, *args, **kwargs)

        # 记录操作日志
        if response.status_code == 201:
            channel_name = response.data.get("name", "")
            channel_type = response.data.get("channel_type", "")
            log_operation(
                request,
                "create",
                "system-manager",
                f"新增{channel_type}渠道: {channel_name}",
                target_type="channel",
                target_id=response.data.get("id"),
                target_name=channel_name,
                outcome="success",
            )

        return response

    @HasPermission("channel_list-Edit")
    def update(self, request, *args, **kwargs):
        obj = self.get_object()
        # 校验用户是否有权限访问该渠道
        is_valid, error_response = self._validate_channel_permission(request, obj)
        if not is_valid:
            return error_response
        is_valid, error_response = self._validate_request_team_permission(request, require_team=True)
        if not is_valid:
            return error_response
        readonly_response = self._reject_if_opspilot_managed(request, obj)
        if readonly_response:
            return readonly_response

        response = super().update(request, *args, **kwargs)

        # 记录操作日志
        if response.status_code == 200:
            channel_name = response.data.get("name", "")
            channel_type = response.data.get("channel_type", "")
            log_operation(
                request,
                "update",
                "system-manager",
                f"编辑{channel_type}渠道: {channel_name}",
                target_type="channel",
                target_id=obj.id,
                target_name=channel_name,
                outcome="success",
            )

        return response

    @HasPermission("channel_list-Delete")
    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        # 校验用户是否有权限访问该渠道
        is_valid, error_response = self._validate_channel_permission(request, obj)
        if not is_valid:
            return error_response
        readonly_response = self._reject_if_opspilot_managed(request, obj)
        if readonly_response:
            return readonly_response

        channel_name = obj.name
        channel_type = obj.channel_type

        response = super().destroy(request, *args, **kwargs)

        # 记录操作日志
        if response.status_code == 204:
            log_operation(
                request,
                "delete",
                "system-manager",
                f"删除{channel_type}渠道: {channel_name}",
                target_type="channel",
                target_id=obj.id,
                target_name=channel_name,
                outcome="success",
            )

        return response

    @action(methods=["POST"], detail=True)
    @HasPermission("channel_list-Edit")
    def update_settings(self, request, *args, **kwargs):
        obj: Channel = self.get_object()
        # 校验用户是否有权限访问该渠道
        is_valid, error_response = self._validate_channel_permission(request, obj)
        if not is_valid:
            return error_response
        readonly_response = self._reject_if_opspilot_managed(request, obj)
        if readonly_response:
            return readonly_response

        config = request.data["config"]
        if obj.channel_type == "email":
            obj.encrypt_field("smtp_pwd", config)
            config.setdefault("smtp_pwd", obj.config["smtp_pwd"])
        elif obj.channel_type == "enterprise_wechat":
            obj.encrypt_field("secret", config)
            obj.encrypt_field("token", config)
            obj.encrypt_field("aes_key", config)
            config.setdefault("secret", obj.config["secret"])
            config.setdefault("token", obj.config["token"])
            config.setdefault("aes_key", obj.config["aes_key"])
        elif obj.channel_type == "enterprise_wechat_bot":
            obj.encrypt_field("webhook_url", config)
            config.setdefault("webhook_url", obj.config["webhook_url"])
        elif obj.channel_type == "nats":
            try:
                serializer = ChannelSerializer(instance=obj, context={"request": request})
                serializer.validate_nats_config(config)
                serializer.validate_nats_subject_key_unique(config, exclude_channel_id=obj.pk)
            except serializers.ValidationError as exc:
                return Response({"result": False, "message": exc.detail}, status=400)
        obj.config = config
        obj.save()

        # 记录操作日志
        log_operation(
            request,
            "update",
            "system-manager",
            f"编辑{obj.channel_type}渠道: {obj.name}",
            target_type="channel",
            target_id=obj.id,
            target_name=obj.name,
            outcome="success",
        )

        return JsonResponse({"result": True})

    @action(methods=["GET"], detail=False)
    @HasPermission("channel_list-View")
    def account_association_options(self, request, *args, **kwargs):
        provider = provider_for_group_channel(request.query_params.get("channel_type") or "")
        if not provider:
            return JsonResponse({"result": True, "data": []})
        rows = (
            IMAccountAssociation.objects.select_related("integration_instance")
            .filter(integration_instance__provider_key=provider)
            .order_by("name", "id")
        )
        data = [
            {
                "id": item.id,
                "name": item.name,
                "integration_instance_id": item.integration_instance_id,
                "integration_instance_name": item.integration_instance.name,
            }
            for item in rows
        ]
        return JsonResponse({"result": True, "data": data})

    def _prepare_group_test_mention(self, request, test_channel, content):
        """选了账号关联时，用当前登录用户的接收标识生成真正的 @。

        未选择时保持原来的显示名文本，方便只验证 Webhook。
        """
        association_id = request.data.get("account_association")
        receiver_name = getattr(request.user, "display_name", None) or request.user.username
        if not association_id:
            return content, [receiver_name], {}

        loader = self._get_loader(request)
        association = IMAccountAssociation.objects.select_related("integration_instance").filter(id=association_id).first()
        if association is None:
            return Response({"result": False, "message": loader.get("error.account_association_not_found")}, status=400)
        provider = provider_for_group_channel(test_channel.channel_type)
        if association.integration_instance.provider_key != provider:
            return Response({"result": False, "message": loader.get("error.account_association_provider_mismatch")}, status=400)
        if association.status != IMAccountAssociationStatusChoices.READY:
            return Response({"result": False, "message": loader.get("error.account_association_not_ready")}, status=400)

        domain = getattr(request.user, "domain", None) or "domain.com"
        user = User.objects.filter(username=request.user.username, domain=domain).first()
        if user is None:
            return Response({"result": False, "message": "Current user not found"}, status=400)

        test_channel.account_association = association
        mention_text, at_user_ids, at_mobiles = mentions_for_group_channel(test_channel, [user.id])
        if not mention_text and not at_user_ids and not at_mobiles:
            return Response({"result": False, "message": loader.get("error.account_association_test_receiver_unavailable")}, status=400)

        separator = "<br>" if test_channel.channel_type == ChannelChoices.DINGTALK_BOT else "\n"
        if mention_text:
            content = f"{content}{separator}{mention_text}"
        at_kwargs = {}
        if test_channel.channel_type == ChannelChoices.DINGTALK_BOT:
            at_kwargs = {"at_user_ids": at_user_ids, "at_mobiles": at_mobiles}
        elif test_channel.channel_type == ChannelChoices.TEAMS_BOT:
            at_kwargs = {"mention_targets": at_user_ids}
        return content, [], at_kwargs

    @staticmethod
    def _saved_template_test_params(channel, mode):
        stored = channel.config if isinstance(channel.config, dict) else {}
        rows = stored.get("parameters") or []
        if not isinstance(rows, list) or not rows:
            return {} if mode == "named" else []
        if mode == "named":
            params = {}
            for item in rows:
                if not isinstance(item, dict):
                    continue
                name = item.get("name") if isinstance(item.get("name"), str) else ""
                value = item.get("test_value") if isinstance(item.get("test_value"), str) else ""
                params[name] = value
            return params
        values = []
        for item in rows:
            if isinstance(item, dict) and isinstance(item.get("test_value"), str):
                values.append(item["test_value"])
            else:
                values.append("")
        return values

    @staticmethod
    def _fixed_template_test_copy(channel, user):
        channel_name = channel.name or "Test Channel"
        receiver_name = getattr(user, "display_name", None) or getattr(user, "username", None) or ""
        title = f"[{channel_name}] Test Message"
        content = f"This is a test message from channel '{channel_name}'. Receiver: {receiver_name}"
        return title, content

    def _test_saved_cloud_channel(self, request, channel_type):
        loader = self._get_loader(request)
        channel = Channel.objects.filter(id=request.data.get("channel_id"), channel_type=channel_type).first()
        if channel is None:
            return Response({"result": False, "message": loader.get("error.cloud_test_requires_saved_channel")}, status=400)
        is_valid, error_response = self._validate_channel_permission(request, channel)
        if not is_valid:
            return error_response
        domain = getattr(request.user, "domain", None) or "domain.com"
        user = User.objects.filter(username=request.user.username, domain=domain).first()
        if user is None or not (user.phone or "").strip():
            return Response({"result": False, "message": loader.get("error.cloud_test_phone_missing")}, status=400)
        title, content = self._fixed_template_test_copy(channel, user)
        result = send_cloud_notification(channel, title, content, [user.id], template_params=request.data.get("template_params"))
        return Response(
            {"result": result.get("result"), "message": result.get("message"), "recipients": result.get("recipients")},
            status=200 if result.get("result") else 400,
        )

    def _test_saved_pack_channel(self, request, channel_type):
        loader = self._get_loader(request)
        channel = Channel.objects.filter(id=request.data.get("channel_id"), channel_type=channel_type).first()
        if channel is None:
            return Response({"result": False, "message": loader.get("error.cloud_test_requires_saved_channel")}, status=400)
        is_valid, error_response = self._validate_channel_permission(request, channel)
        if not is_valid:
            return error_response
        manifest = notification_manifest(channel_type)
        capability = notification_capability(manifest)
        receivers = []
        title, content = self._fixed_template_test_copy(channel, request.user)
        template_params = None
        if capability is not None and capability.delivery == "template":
            domain = getattr(request.user, "domain", None) or "domain.com"
            user = User.objects.filter(username=request.user.username, domain=domain).first()
            if user is None or not (user.phone or "").strip():
                return Response({"result": False, "message": loader.get("error.cloud_test_phone_missing")}, status=400)
            receivers = [user.id]
            title, content = self._fixed_template_test_copy(channel, user)
            template_params = self._saved_template_test_params(channel, capability.parameter_mode)
        elif capability is not None and capability.delivery == "body":
            domain = getattr(request.user, "domain", None) or "domain.com"
            user = User.objects.filter(username=request.user.username, domain=domain).first()
            if user is not None:
                receivers = [user.id]
        result = send_loaded_notification_channel(channel, title, content, receivers, template_params=template_params)
        return Response(
            {"result": result.get("result"), "message": result.get("message"), "recipients": result.get("recipients")},
            status=200 if result.get("result") else 400,
        )

    @action(methods=["POST"], detail=False)
    @HasPermission("channel_list-Edit")
    def test_send(self, request, *args, **kwargs):
        channel_type = request.data.get("channel_type")
        config = request.data.get("config") or {}
        channel_name = request.data.get("name") or "Test Channel"

        supported_types = {
            ChannelChoices.EMAIL,
            ChannelChoices.ENTERPRISE_WECHAT_BOT,
            ChannelChoices.FEISHU_BOT,
            ChannelChoices.DINGTALK_BOT,
            ChannelChoices.TEAMS_BOT,
            ChannelChoices.CUSTOM_WEBHOOK,
        }
        if channel_type in {ChannelChoices.SMS, ChannelChoices.VOICE}:
            return self._test_saved_cloud_channel(request, channel_type)
        if is_loaded_notification_channel(channel_type):
            return self._test_saved_pack_channel(request, channel_type)
        if channel_type not in supported_types:
            return Response({"result": False, "message": "Unsupported channel type"}, status=400)

        test_channel = Channel(name=channel_name, channel_type=channel_type, config=config, description="", team=[])
        title = f"[{channel_name}] Test Message"
        receiver_name = getattr(request.user, "display_name", None) or request.user.username
        content = f"This is a test message from channel '{channel_name}'.<br/>Receiver: {receiver_name}"
        receivers = [receiver_name]
        at_kwargs = {}
        if provider_for_group_channel(channel_type):
            prepared = self._prepare_group_test_mention(request, test_channel, content)
            if isinstance(prepared, Response):
                return prepared
            content, receivers, at_kwargs = prepared

        if channel_type == ChannelChoices.EMAIL:
            # request.user 是 base.User；发信收件人必须定位到同 username/domain 的 system_mgmt.User，
            # 不能用 base 主键去查业务用户表（两表自增 id 不对齐）。
            domain = getattr(request.user, "domain", None) or "domain.com"
            user_list = User.objects.filter(username=request.user.username, domain=domain)
            if not user_list.exists():
                return Response({"result": False, "message": "Current user not found"}, status=400)
            if not user_list.exclude(email="").exists():
                return Response({"result": False, "message": "Current user email is empty"}, status=400)
            result = send_email(test_channel, title, content, user_list)
        elif channel_type == ChannelChoices.ENTERPRISE_WECHAT_BOT:
            result = send_by_wecom_bot(test_channel, content, receivers)
        elif channel_type == ChannelChoices.FEISHU_BOT:
            result = send_by_feishu_bot(test_channel, title, content, receivers)
        elif channel_type == ChannelChoices.CUSTOM_WEBHOOK:
            result = send_by_custom_webhook(test_channel, content, receivers)
        elif channel_type == ChannelChoices.TEAMS_BOT:
            result = send_by_teams_bot(test_channel, title, content, mention_targets=at_kwargs.get("mention_targets"))
        else:
            result = send_by_dingtalk_bot(test_channel, title, content, receivers, **at_kwargs)

        if result.get("result") is False:
            if result.get("code") == NETWORK_WHITELIST_REQUIRED or result.get("message") == "webhook domain or IP not in whitelist":
                return JsonResponse(build_network_whitelist_error_payload(self._get_loader(request)), status=400)
            return Response({"result": False, "message": result.get("message") or "Test send failed"}, status=400)

        if channel_type != ChannelChoices.EMAIL:
            if result.get("errcode") not in (None, 0) or result.get("code") not in (None, 0):
                return Response(
                    {
                        "result": False,
                        "message": result.get("errmsg") or result.get("msg") or result.get("message") or "Test send failed",
                    },
                    status=400,
                )

        return Response({"result": True})


class TemplateFilter(FilterSet):
    channel_type = filters.CharFilter(field_name="channel_type", lookup_expr="exact")
    name = filters.CharFilter(field_name="name", lookup_expr="lte")
