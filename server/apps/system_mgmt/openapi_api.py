"""ITSM 用户目录、组织目录与通知渠道统一 OpenAPI 网关端点。"""

import base64
import binascii
import unicodedata

from django.db.models import CharField, F, Q, Value

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.openapi.decorators import openapi_expose
from apps.core.openapi.dispatcher import _check_permission
from apps.core.openapi.opspilot_builtin_scope import CATALOG_ENDPOINT, OPSPILOT_BUILTIN_ENDPOINTS
from apps.core.openapi.registry import default_registry
from apps.core.openapi.schema import serializer_to_schema
from apps.core.openapi.token_scope import endpoint_key
from apps.core.utils.current_team_scope import _normalize_organization_ids
from apps.system_mgmt.models import Group, Role
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.models.channel import Channel, ChannelChoices
from apps.system_mgmt.models.im_notification_channel import IMNotificationChannel
from apps.system_mgmt.nats import channels as notification_channels
from apps.system_mgmt.nats.channels import _channel_has_organization, _notification_channel_capabilities
from apps.system_mgmt.openapi_serializers import (
    BuiltinCatalogResponseSerializer,
    GroupPageResponseSerializer,
    NotificationChannelPageResponseSerializer,
    NotificationSendResponseSerializer,
    SystemMgmtGroupsQuerySerializer,
    SystemMgmtNotificationChannelQuerySerializer,
    SystemMgmtNotificationSendSerializer,
    SystemMgmtOpenApiCatalogQuerySerializer,
    SystemMgmtUsersQuerySerializer,
    UserPageResponseSerializer,
)
from apps.system_mgmt.services.capability_contract_service import get_integration_capability_availability
from apps.system_mgmt.services.im_notification_service import send_im_notification
from apps.system_mgmt.services.notification_tag import channel_tag_tokens
from apps.system_mgmt.utils.group_utils import GroupUtils
from apps.system_mgmt.utils.i18n import localized_channel_description, system_mgmt_message

_ORG_SCOPE = (
    "组织口径：系统令牌授权范围为单个 Acting-Team；不传 group_id 时从该组织查起；"
    "include_children 默认 false，为 true 时只加入执行身份有权访问的子组织。"
    "平台超管（内置 admin 或 system-manager 的 admin，含组织继承角色）不受该范围限制，"
    "不传 group_id 时返回全部活动组织与全部用户"
)
_TEAM_OUT_OF_SCOPE_MESSAGE = "无权访问该组织"
_GROUP_UNAVAILABLE_MESSAGE = "指定组织不存在或已归档"
_CHANNEL_NOT_FOUND_MESSAGE = "通知渠道不存在。"
_CHANNEL_UNSUPPORTED_MESSAGE = "该通知渠道不支持外部投递。"
_CHANNEL_TYPE_MISMATCH_MESSAGE = "通知渠道类型不匹配。"
_RECIPIENT_OUT_OF_SCOPE_MESSAGE = "通知接收人不在授权组织内。"
_RECIPIENT_INVALID_MESSAGE = "通知接收人不符合渠道能力。"
_EMAIL_ATTACHMENT_EXTENSIONS = frozenset({"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "csv", "txt", "png", "jpg", "jpeg", "gif", "zip"})
_EMAIL_ATTACHMENT_MAX_BASE64_BYTES = 2_621_440
_EMAIL_ATTACHMENT_INVALID_MESSAGE = "邮件附件格式不正确。"
_EMAIL_ATTACHMENT_COUNT_MESSAGE = "邮件附件只能有 1 个。"
_EMAIL_ATTACHMENT_FILENAME_MESSAGE = "邮件附件文件名不合法。"
_EMAIL_ATTACHMENT_EXTENSION_MESSAGE = "邮件附件扩展名不在允许范围内。"
_EMAIL_ATTACHMENT_BASE64_MESSAGE = "邮件附件内容不是标准 base64。"
_EMAIL_ATTACHMENT_SIZE_MESSAGE = "邮件附件的 base64 内容不能超过 2.5 MiB。"
_DELIVERY_FAILED_MESSAGE = "通知渠道投递失败。"
# 只放可对 ITSM 投递的渠道类型。NATS 会转到内部方法，实例增减也不在这里注册新路径。
_EXTERNAL_NOTIFICATION_CHANNEL_TYPES = frozenset(
    {
        ChannelChoices.EMAIL,
        ChannelChoices.ENTERPRISE_WECHAT,
        ChannelChoices.ENTERPRISE_WECHAT_BOT,
        ChannelChoices.FEISHU_BOT,
        ChannelChoices.DINGTALK_BOT,
        ChannelChoices.TEAMS_BOT,
        ChannelChoices.CUSTOM_WEBHOOK,
        ChannelChoices.SMS,
        ChannelChoices.VOICE,
    }
)
_CHANNEL_CATALOG_SUMMARY = (
    "分页查询当前组织可外部投递的通知渠道。普通渠道和 IM 应用通知一起返回，"
    "用 channel_type 区分，IM 应用通知的值是 im_notification。每条渠道的 send_parameters 说明投递接口要传的字段，"
    "渠道类型不同，标题是否生效、接收人怎么填会不一样。渠道实例以本接口实时返回为准，"
    "新增或停用渠道不新增、不删除网关路径。不返回连接配置。NATS 等内部通道不在此目录。" + _ORG_SCOPE
)
_CHANNEL_SEND_SUMMARY = (
    "按通知渠道目录中的 channel_id 和 channel_type 投递一条消息。channel_type 必填，取目录返回的原值。"
    "im_notification 投递 IM 应用通知，其他值投递对应的普通渠道。"
    "recipient_mode=system_user 时 receivers 为用户目录中的用户 ID 字符串；"
    "recipient_mode=free_text 时 receivers 为渠道侧接收人名。"
    "短信和语音使用 template_params 传递模板变量。渠道登记了变量时必须传："
    "阿里云传 JSON 对象，键与渠道参数名一致；腾讯云传字符串数组，长度和顺序与渠道参数一致。"
    "值必须是非空字符串。没有登记变量时省略或传空，传入变量会在本地被拒绝。"
    "邮件等其他渠道可以不传，传了也会被忽略。"
    "邮件渠道可以省略附件。attachments 是最多 1 个对象的数组，每个对象只有 filename 和 content。"
    "content 为标准 base64，不超过 2.5 MiB。其他渠道忽略附件。不投递内部 NATS 通道。" + _ORG_SCOPE
)


def _soft_error(message):
    return {"result": False, "message": message}


def _channel_delivery_accepted(result):
    """与公开投递一致：只有非字典或 result 明确为 false 才拒绝。"""
    return isinstance(result, dict) and result.get("result") is not False


def _channel_delivery_failure_message(result):
    if isinstance(result, dict):
        for key in ("errmsg", "msg", "message"):
            value = result.get(key)
            if value:
                return str(value)
    return _DELIVERY_FAILED_MESSAGE


def _injected_team_ids(team):
    try:
        return sorted(_normalize_organization_ids(team or []))
    except BaseAppException:
        return []


def _load_actor(user_info):
    username = (user_info or {}).get("user")
    domain = (user_info or {}).get("domain") or "domain.com"
    if not username:
        return None
    return SystemUser.objects.filter(username=username, domain=domain).first()


def _openapi_locale(user_info):
    actor = _load_actor(user_info)
    return getattr(actor, "locale", None) or "zh-Hans"


def _group_unavailable(group_id):
    if group_id is None:
        return True
    group = Group.objects.filter(pk=group_id).first()
    return group is None or bool(group.is_delete)


def _actor_group_ids(actor):
    try:
        return list(_normalize_organization_ids(getattr(actor, "group_list", None) or []))
    except BaseAppException:
        return []


def _platform_admin_role_ids():
    return set(Role.objects.filter(name="admin").filter(Q(app="") | Q(app="system-manager")).values_list("id", flat=True))


def _platform_auditor_role_ids():
    return set(Role.objects.filter(name="auditor").filter(Q(app="") | Q(app="system-manager")).values_list("id", flat=True))


def _actor_is_platform_superuser(actor):
    """平台超管只认持久化角色，不接受请求参数声明。"""
    from apps.system_mgmt.nats.common import get_user_all_roles

    role_ids = get_user_all_roles(actor)
    if not role_ids:
        return False
    admin_role_ids = _platform_admin_role_ids()
    return bool(admin_role_ids.intersection(role_ids))


def _actor_is_platform_auditor(actor):
    """平台审计员只认持久化角色；与超管互斥，超管赢。"""
    if _actor_is_platform_superuser(actor):
        return False
    from apps.system_mgmt.nats.common import get_user_all_roles

    role_ids = get_user_all_roles(actor)
    if not role_ids:
        return False
    return bool(_platform_auditor_role_ids().intersection(role_ids))


def _actor_has_unrestricted_org_scope(actor):
    return _actor_is_platform_superuser(actor) or _actor_is_platform_auditor(actor)


def _users_platform_superuser_flags(users):
    """与 _actor_is_platform_superuser 同一口径：个人角色 + 组织角色（含继承）。"""
    from apps.system_mgmt.nats.common import _collect_ancestor_group_ids

    flags = {user.id: False for user in users}
    admin_role_ids = _platform_admin_role_ids()
    if not admin_role_ids:
        return flags

    pending = []
    for user in users:
        if admin_role_ids.intersection(user.role_list or []):
            flags[user.id] = True
        else:
            pending.append(user)
    if not pending:
        return flags

    seed_ids = []
    for user in pending:
        for raw in user.group_list or []:
            try:
                seed_ids.append(int(raw))
            except (TypeError, ValueError):
                continue
    ancestor_ids = _collect_ancestor_group_ids(seed_ids) if seed_ids else set()
    groups = {group.id: group for group in GroupUtils.active_queryset(id__in=ancestor_ids).prefetch_related("roles")} if ancestor_ids else {}
    for user in pending:
        stack = []
        for raw in user.group_list or []:
            try:
                stack.append(int(raw))
            except (TypeError, ValueError):
                continue
        visited = set()
        group_role_ids = set()
        while stack:
            group_id = stack.pop()
            if group_id in visited:
                continue
            visited.add(group_id)
            group = groups.get(group_id)
            if not group:
                continue
            for role in group.roles.all():
                group_role_ids.add(role.id)
            parent_id = group.parent_id
            if parent_id:
                parent = groups.get(parent_id)
                if parent and parent.allow_inherit_roles:
                    stack.append(parent_id)
        flags[user.id] = bool(group_role_ids & admin_role_ids)
    return flags


def _active_group_ids():
    return list(GroupUtils.active_queryset().order_by("id").values_list("id", flat=True))


def _superuser_query_group_ids(group_id, include_children):
    if group_id is None:
        return _active_group_ids()
    if include_children:
        return sorted(int(gid) for gid in GroupUtils.get_group_with_descendants(group_id))
    return [int(group_id)]


def _authorized_group_ids(user_groups, team_ids, include_children):
    allowed = set()
    for team_id in team_ids:
        allowed.update(
            GroupUtils.get_user_authorized_child_groups(
                user_groups,
                team_id,
                include_children=bool(include_children),
            )
        )
    return allowed


def _resolve_query_group_ids(*, team, user_info, group_id, include_children):
    """按网关注入身份解析本次可查询的活动组织 id 集合。

    返回 (query_ids, error, superuser)。平台超管豁免组织范围：
    不传 group_id 时 query_ids 为全部活动组织；传了则按该组织（及子组织）查询，不再校验归属。
    """
    injected = _injected_team_ids(team)
    if group_id is not None and _group_unavailable(group_id):
        return None, _soft_error(_GROUP_UNAVAILABLE_MESSAGE), False

    actor = _load_actor(user_info)
    if actor is None:
        return None, _soft_error(_TEAM_OUT_OF_SCOPE_MESSAGE), False
    if _actor_has_unrestricted_org_scope(actor):
        return _superuser_query_group_ids(group_id, include_children), None, True

    if not injected:
        return None, _soft_error(_TEAM_OUT_OF_SCOPE_MESSAGE), False
    if group_id is None and len(injected) == 1 and _group_unavailable(injected[0]):
        return None, _soft_error(_GROUP_UNAVAILABLE_MESSAGE), False

    user_groups = _actor_group_ids(actor)
    allowed = _authorized_group_ids(user_groups, injected, include_children)
    query_root = group_id if group_id is not None else None
    if query_root is not None:
        if query_root not in allowed:
            return None, _soft_error(_TEAM_OUT_OF_SCOPE_MESSAGE), False
        query_ids = GroupUtils.get_user_authorized_child_groups(
            user_groups,
            query_root,
            include_children=bool(include_children),
        )
    else:
        query_ids = sorted(allowed)
    if not query_ids:
        return None, _soft_error(_TEAM_OUT_OF_SCOPE_MESSAGE), False
    return [int(group_pk) for group_pk in query_ids], None, False


def _users_in_groups_query(group_ids):
    query = Q()
    for group_id in group_ids:
        gid = int(group_id)
        query |= Q(group_list__contains=gid) | Q(group_list__contains=[gid])
    return query


def _page_window(results, page, page_size, count):
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "items": results,
        "results": results,
    }


def _text(value):
    return "" if value is None else str(value)


def _id_list(raw_ids):
    ids = []
    seen = set()
    for raw in raw_ids or []:
        try:
            item_id = int(raw)
        except (TypeError, ValueError):
            continue
        if item_id not in seen:
            seen.add(item_id)
            ids.append(item_id)
    ids.sort()
    return [str(item_id) for item_id in ids]


def _serialize_user(user, authorized_group_ids, *, is_superuser=False):
    allowed = set(authorized_group_ids)
    group_ids = []
    seen = set()
    for raw in user.group_list or []:
        try:
            gid = int(raw)
        except (TypeError, ValueError):
            continue
        if gid in allowed and gid not in seen:
            seen.add(gid)
            group_ids.append(gid)
    group_ids.sort()
    manager_id = user.manager_id
    return {
        "id": str(user.id),
        "username": _text(user.username),
        "domain": _text(user.domain),
        "display_name": _text(user.display_name),
        "email": _text(user.email),
        "phone": _text(user.phone),
        "disabled": bool(user.disabled),
        "locale": _text(user.locale),
        "timezone": _text(user.timezone),
        "group_list": [str(gid) for gid in group_ids],
        "role_list": _id_list(user.role_list),
        "job_title": _text(user.job_title),
        "employee_no": _text(user.employee_no),
        "manager_id": str(manager_id) if manager_id else None,
        "employment_status": _text(user.employment_status),
        "is_superuser": bool(is_superuser),
    }


def _serialize_group(group, result_ids):
    parent_id = group.parent_id
    if not parent_id or parent_id not in result_ids:
        serialized_parent = None
    else:
        serialized_parent = str(parent_id)
    return {
        "id": str(group.id),
        "name": group.name,
        "parent_id": serialized_parent,
        "is_virtual": bool(group.is_virtual),
    }


def _apply_user_selectors(queryset, *, user_id, username, usernames, search, disabled):
    if user_id not in (None, ""):
        queryset = queryset.filter(pk=int(user_id))
    elif username:
        queryset = queryset.filter(username=username)
    elif usernames:
        queryset = queryset.filter(username__in=list(usernames))
    elif search:
        queryset = queryset.filter(Q(username__icontains=search) | Q(display_name__icontains=search) | Q(email__icontains=search))
    if disabled is not None:
        queryset = queryset.filter(disabled=bool(disabled))
    return queryset


@openapi_expose(
    path="system-mgmt/users",
    method="GET",
    schema=SystemMgmtUsersQuerySerializer,
    response_schema=UserPageResponseSerializer,
    inject="team_list_with_user",
    permission="user_group-View",
    permission_app="system-manager",
    summary=f"分页查询用户目录（{_ORG_SCOPE}）",
)
def openapi_list_users(
    page=1,
    page_size=200,
    group_id=None,
    include_children=False,
    user_id="",
    username="",
    usernames=None,
    search="",
    disabled=None,
    *,
    team=None,
    user_info=None,
):
    query_ids, error, superuser = _resolve_query_group_ids(
        team=team,
        user_info=user_info,
        group_id=group_id,
        include_children=include_children,
    )
    if error is not None:
        return error
    if superuser and group_id is None:
        queryset = SystemUser.objects.all()
    elif not query_ids:
        return _page_window([], page, page_size, 0)
    else:
        queryset = SystemUser.objects.filter(_users_in_groups_query(query_ids))
    queryset = _apply_user_selectors(
        queryset,
        user_id=user_id,
        username=username,
        usernames=usernames,
        search=search,
        disabled=disabled,
    )
    user_query = (
        queryset.only(
            "id",
            "username",
            "domain",
            "display_name",
            "email",
            "phone",
            "disabled",
            "locale",
            "timezone",
            "group_list",
            "role_list",
            "job_title",
            "employee_no",
            "manager_id",
            "employment_status",
        )
        .order_by("id")
        .distinct()
    )
    count = user_query.count()
    start = (page - 1) * page_size
    users = list(user_query[start : start + page_size])
    visible_group_ids = _active_group_ids() if superuser else query_ids
    superuser_flags = _users_platform_superuser_flags(users)
    serialized = [_serialize_user(user, visible_group_ids, is_superuser=superuser_flags.get(user.id, False)) for user in users]
    return _page_window(serialized, page, page_size, count)


@openapi_expose(
    path="system-mgmt/groups",
    method="GET",
    schema=SystemMgmtGroupsQuerySerializer,
    response_schema=GroupPageResponseSerializer,
    inject="team_list_with_user",
    permission="user_group-View",
    permission_app="system-manager",
    summary=f"分页查询组织目录（{_ORG_SCOPE}）",
)
def openapi_list_groups(
    page=1,
    page_size=200,
    group_id=None,
    include_children=False,
    *,
    team=None,
    user_info=None,
):
    query_ids, error, _ = _resolve_query_group_ids(
        team=team,
        user_info=user_info,
        group_id=group_id,
        include_children=include_children,
    )
    if error is not None:
        return error
    if not query_ids:
        return _page_window([], page, page_size, 0)
    queryset = GroupUtils.active_queryset(id__in=query_ids).only("id", "name", "parent_id", "is_virtual").order_by("id")
    count = queryset.count()
    start = (page - 1) * page_size
    groups = list(queryset[start : start + page_size])
    parents = {group.parent_id for group in groups if group.parent_id}
    parent_ids = set(queryset.filter(pk__in=parents).values_list("pk", flat=True))
    serialized = [_serialize_group(group, parent_ids) for group in groups]
    return _page_window(serialized, page, page_size, count)


def _send_parameter(name, value_type, required, description):
    return {"name": name, "type": value_type, "required": required, "description": description}


def _send_parameter_text(locale, name, **values):
    return system_mgmt_message(locale, f"channel.send_parameter.{name}", **values)


def _typed_send_parameter_name(prefix, value, known):
    if value in known:
        return f"{prefix}_{value}"
    return f"{prefix}_default"


def _notification_send_parameters(channel, locale):
    capability = _notification_channel_capabilities(channel)
    recipient_mode = capability["recipient_mode"]
    parameters = [
        _send_parameter(
            "channel_id",
            "integer",
            True,
            _send_parameter_text(locale, "channel_id", channel_id=channel.id, channel_name=channel.name),
        ),
        _send_parameter(
            "channel_type",
            "string",
            True,
            _send_parameter_text(locale, "channel_type", channel_type=channel.channel_type),
        ),
        _send_parameter(
            "title",
            "string",
            False,
            _send_parameter_text(locale, _typed_send_parameter_name("title", channel.channel_type, _EXTERNAL_NOTIFICATION_CHANNEL_TYPES)),
        ),
        _send_parameter(
            "content",
            "string",
            True,
            _send_parameter_text(locale, _typed_send_parameter_name("content", channel.channel_type, _EXTERNAL_NOTIFICATION_CHANNEL_TYPES)),
        ),
        _send_parameter(
            "receivers",
            "string[]",
            True,
            _send_parameter_text(locale, _typed_send_parameter_name("receivers", recipient_mode, {"system_user", "free_text"})),
        ),
    ]
    if channel.channel_type == ChannelChoices.EMAIL:
        parameters.append(
            _send_parameter(
                "attachments",
                "object[]",
                False,
                _send_parameter_text(locale, "attachments"),
            )
        )
    if channel.channel_type in {ChannelChoices.SMS, ChannelChoices.VOICE}:
        provider = (channel.config or {}).get("provider")
        shape = "aliyun" if provider == "aliyun" else "tencent"
        parameters.append(
            _send_parameter(
                "template_params",
                "object" if shape == "aliyun" else "array",
                False,
                _send_parameter_text(locale, f"template_params_{channel.channel_type}_{shape}"),
            )
        )
    return parameters


def _openapi_notification_channel(channel, locale):
    if isinstance(channel, IMNotificationChannel):
        return _openapi_im_notification_channel(channel, locale)
    item = _notification_channel_capabilities(channel)
    item["send_parameters"] = _notification_send_parameters(channel, locale)
    item["tag"] = channel_tag_tokens(channel)
    return item


def _im_notification_is_available(channel):
    association = getattr(channel, "account_association", None)
    if not channel.enabled or association is None or association.status != "ready":
        return False
    availability = get_integration_capability_availability(channel.integration_instance, "im_notification")
    return bool(availability.get("available"))


def _openapi_im_notification_channel(channel, locale):
    return {
        "id": channel.id,
        "name": channel.name,
        "channel_type": IMNotificationChannel.CHANNEL_TYPE,
        "description": localized_channel_description(channel.description),
        "delivery_mode": "message",
        "recipient_mode": "system_user",
        "availability": "available" if _im_notification_is_available(channel) else "unavailable",
        "send_parameters": [
            _send_parameter(
                "channel_id",
                "integer",
                True,
                _send_parameter_text(locale, "channel_id", channel_id=channel.id, channel_name=channel.name),
            ),
            _send_parameter("channel_type", "string", True, _send_parameter_text(locale, "channel_type_im")),
            _send_parameter("title", "string", False, _send_parameter_text(locale, "title_im_notification")),
            _send_parameter("content", "string", True, _send_parameter_text(locale, "content_im_notification")),
            _send_parameter("receivers", "string[]", True, _send_parameter_text(locale, "receivers_system_user")),
        ],
        "tag": channel_tag_tokens(channel),
    }


def _channels_matching_tags(queryset, tag_pairs):
    wanted = {tuple(pair) for pair in tag_pairs or []}
    if not wanted:
        return queryset
    matched = Q()
    for key, value in wanted:
        matched |= Q(tags__key=key, tags__value=value)
    return queryset.filter(matched).distinct()


def _team_overlap_q(organization_ids):
    query = Q()
    for raw in organization_ids or []:
        try:
            group_id = int(raw)
        except (TypeError, ValueError):
            continue
        text = str(group_id)
        query |= Q(team__contains=group_id) | Q(team__contains=[group_id]) | Q(team__contains=text) | Q(team__contains=[text])
    return query


def _catalog_keys(queryset, catalog_type):
    if catalog_type is None:
        labeled = queryset.annotate(catalog_type=F("channel_type"))
    else:
        labeled = queryset.annotate(catalog_type=Value(catalog_type, output_field=CharField(max_length=30)))
    return labeled.order_by().values("id", "catalog_type").distinct()


def _channels_for_catalog_keys(keys):
    channel_ids = [row["id"] for row in keys if row["catalog_type"] != IMNotificationChannel.CHANNEL_TYPE]
    im_ids = [row["id"] for row in keys if row["catalog_type"] == IMNotificationChannel.CHANNEL_TYPE]
    channels = {item.id: item for item in Channel.objects.filter(id__in=channel_ids).prefetch_related("tags")}
    im_channels = {
        item.id: item
        for item in IMNotificationChannel.objects.filter(id__in=im_ids)
        .select_related("integration_instance", "account_association")
        .prefetch_related("tags")
    }
    loaded = []
    for row in keys:
        if row["catalog_type"] == IMNotificationChannel.CHANNEL_TYPE:
            item = im_channels.get(row["id"])
        else:
            item = channels.get(row["id"])
        if item is not None:
            loaded.append(item)
    return loaded


def _notification_channel_page(query_ids, tag_pairs, page, page_size, locale):
    team_q = _team_overlap_q(query_ids)
    if not team_q:
        return _page_window([], page, page_size, 0)
    channels = _catalog_keys(
        _channels_matching_tags(
            Channel.objects.filter(channel_type__in=_EXTERNAL_NOTIFICATION_CHANNEL_TYPES),
            tag_pairs,
        ).filter(team_q),
        None,
    )
    im_channels = _catalog_keys(
        _channels_matching_tags(IMNotificationChannel.objects.select_related("account_association").all(), tag_pairs).filter(team_q),
        IMNotificationChannel.CHANNEL_TYPE,
    )
    merged = channels.union(im_channels).order_by("id", "catalog_type")
    count = merged.count()
    start = (page - 1) * page_size
    keys = list(merged[start : start + page_size])
    results = [_openapi_notification_channel(channel, locale) for channel in _channels_for_catalog_keys(keys)]
    return _page_window(results, page, page_size, count)


def _user_in_groups(user, query_ids):
    allowed = {int(group_id) for group_id in query_ids}
    for value in user.group_list or []:
        try:
            group_id = int(value.get("id") if isinstance(value, dict) else value)
        except (TypeError, ValueError, AttributeError):
            continue
        if group_id in allowed:
            return True
    return False


def _system_user_recipients_in_scope(receivers, query_ids):
    try:
        recipient_ids = [int(item) for item in receivers]
    except (TypeError, ValueError):
        return _soft_error(_RECIPIENT_INVALID_MESSAGE)
    if any(item <= 0 for item in recipient_ids):
        return _soft_error(_RECIPIENT_INVALID_MESSAGE)
    users = list(SystemUser.objects.filter(id__in=set(recipient_ids)).only("id", "group_list"))
    if len(users) != len(set(recipient_ids)) or any(not _user_in_groups(user, query_ids) for user in users):
        return _soft_error(_RECIPIENT_OUT_OF_SCOPE_MESSAGE)
    return None


@openapi_expose(
    path="system-mgmt/notification-channels",
    method="GET",
    schema=SystemMgmtNotificationChannelQuerySerializer,
    response_schema=NotificationChannelPageResponseSerializer,
    inject="team_list_with_user",
    permission="channel_list-View",
    permission_app="system-manager",
    summary=_CHANNEL_CATALOG_SUMMARY,
)
def openapi_list_notification_channels(
    page=1,
    page_size=200,
    group_id=None,
    include_children=False,
    tag=None,
    *,
    team=None,
    user_info=None,
):
    query_ids, error, _ = _resolve_query_group_ids(
        team=team,
        user_info=user_info,
        group_id=group_id,
        include_children=include_children,
    )
    if error is not None:
        return error
    if not query_ids:
        return _page_window([], page, page_size, 0)
    return _notification_channel_page(query_ids, tag, page, page_size, _openapi_locale(user_info))


def _filename_has_control_char(filename):
    return any(unicodedata.category(char) == "Cc" for char in filename)


def _email_attachment_extension(filename):
    if "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].lower()


def _email_attachments_for_delivery(raw):
    """邮件渠道才调用。通过时返回发信函数要的列表；空输入表示不带附件。"""
    if raw is None or raw == []:
        return None, None
    if not isinstance(raw, list) or len(raw) != 1:
        return None, _soft_error(_EMAIL_ATTACHMENT_COUNT_MESSAGE)
    item = raw[0]
    if not isinstance(item, dict) or set(item) != {"filename", "content"}:
        return None, _soft_error(_EMAIL_ATTACHMENT_INVALID_MESSAGE)
    filename = item.get("filename")
    content = item.get("content")
    if not isinstance(filename, str) or not isinstance(content, str):
        return None, _soft_error(_EMAIL_ATTACHMENT_INVALID_MESSAGE)
    filename = filename.strip()
    if not filename or len(filename) > 200 or "/" in filename or "\\" in filename or _filename_has_control_char(filename):
        return None, _soft_error(_EMAIL_ATTACHMENT_FILENAME_MESSAGE)
    extension = _email_attachment_extension(filename)
    if extension not in _EMAIL_ATTACHMENT_EXTENSIONS:
        return None, _soft_error(_EMAIL_ATTACHMENT_EXTENSION_MESSAGE)
    if len(content.encode("utf-8")) > _EMAIL_ATTACHMENT_MAX_BASE64_BYTES:
        return None, _soft_error(_EMAIL_ATTACHMENT_SIZE_MESSAGE)
    if content.startswith("data:"):
        return None, _soft_error(_EMAIL_ATTACHMENT_BASE64_MESSAGE)
    try:
        base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError):
        return None, _soft_error(_EMAIL_ATTACHMENT_BASE64_MESSAGE)
    return [{"filename": filename, "content": content}], None


@openapi_expose(
    path="system-mgmt/notification-channels/send",
    method="POST",
    schema=SystemMgmtNotificationSendSerializer,
    response_schema=NotificationSendResponseSerializer,
    inject="team_list_with_user",
    permission="channel_list-Edit",
    permission_app="system-manager",
    summary=_CHANNEL_SEND_SUMMARY,
)
def openapi_send_notification(
    channel_id,
    content,
    receivers,
    channel_type,
    title="",
    template_params=None,
    attachments=None,
    group_id=None,
    include_children=False,
    *,
    team=None,
    user_info=None,
):
    query_ids, error, _ = _resolve_query_group_ids(
        team=team,
        user_info=user_info,
        group_id=group_id,
        include_children=include_children,
    )
    if error is not None:
        return error
    channel_type = str(channel_type or "").strip()
    if channel_type == IMNotificationChannel.CHANNEL_TYPE:
        return _openapi_send_im_notification(channel_id, content, receivers, title, query_ids)
    channel = Channel.objects.filter(id=channel_id).first()
    if channel is None or not query_ids:
        return _soft_error(_CHANNEL_NOT_FOUND_MESSAGE)
    in_scope = _channel_has_organization(channel, query_ids)
    if channel.channel_type not in _EXTERNAL_NOTIFICATION_CHANNEL_TYPES:
        if not in_scope:
            return _soft_error(_TEAM_OUT_OF_SCOPE_MESSAGE)
        return _soft_error(_CHANNEL_UNSUPPORTED_MESSAGE)
    if not in_scope:
        return _soft_error(_TEAM_OUT_OF_SCOPE_MESSAGE)
    if channel.channel_type != channel_type:
        return _soft_error(_CHANNEL_TYPE_MISMATCH_MESSAGE)
    capability = _notification_channel_capabilities(channel)
    if capability["recipient_mode"] == "system_user":
        recipient_error = _system_user_recipients_in_scope(receivers, query_ids)
        if recipient_error is not None:
            return recipient_error
    delivery_attachments = None
    if channel.channel_type == ChannelChoices.EMAIL:
        delivery_attachments, attachment_error = _email_attachments_for_delivery(attachments)
        if attachment_error is not None:
            return attachment_error
    result = notification_channels.send_msg_with_channel(
        channel.id,
        title or "",
        content,
        [str(receiver).strip() for receiver in receivers],
        channel_type=channel.channel_type,
        template_params=template_params,
        **({"attachments": delivery_attachments} if delivery_attachments is not None else {}),
    )
    if not _channel_delivery_accepted(result):
        return _soft_error(_channel_delivery_failure_message(result))
    return {
        "channel_id": channel.id,
        "channel_type": channel.channel_type,
        "delivery_code": "delivered",
    }


def _openapi_send_im_notification(channel_id, content, receivers, title, query_ids):
    channel = IMNotificationChannel.objects.filter(id=channel_id).first()
    if channel is None or not query_ids:
        return _soft_error(_CHANNEL_NOT_FOUND_MESSAGE)
    if not _channel_has_organization(channel, query_ids):
        return _soft_error(_TEAM_OUT_OF_SCOPE_MESSAGE)
    recipient_error = _system_user_recipients_in_scope(receivers, query_ids)
    if recipient_error is not None:
        return recipient_error
    result = send_im_notification(channel.id, title or "", content, list(receivers))
    if not _channel_delivery_accepted(result):
        return _soft_error(_channel_delivery_failure_message(result))
    return {
        "channel_id": channel.id,
        "channel_type": IMNotificationChannel.CHANNEL_TYPE,
        "delivery_code": "delivered",
    }


@openapi_expose(
    path="system-mgmt/openapi-catalog",
    method="GET",
    schema=SystemMgmtOpenApiCatalogQuerySerializer,
    response_schema=BuiltinCatalogResponseSerializer,
    team_free=True,
    permission="",
    summary="查询当前调用人可用的 OpsPilot 内置接口，传入 page 或 page_size 时分页",
    pass_caller=True,
)
def openapi_opspilot_catalog(caller, page=None, page_size=None):
    """指定接口名单和调用人权限的交集。响应不包含本目录。"""
    registered = {endpoint_key(item.method, item.path): item for item in default_registry.endpoints()}
    visible = []
    for key in OPSPILOT_BUILTIN_ENDPOINTS:
        if key == CATALOG_ENDPOINT:
            continue
        endpoint = registered.get(key)
        if endpoint is not None and _check_permission(caller, endpoint):
            visible.append(endpoint)

    result = {}
    if page is not None or page_size is not None:
        page = page or 1
        page_size = page_size or 20
        start = (page - 1) * page_size
        result = {"count": len(visible), "page": page, "page_size": page_size}
        visible = visible[start : start + page_size]
    rows = []
    for endpoint in visible:
        rows.append(
            {
                "method": endpoint.method,
                "path": endpoint.path,
                "summary": endpoint.summary,
                "request_schema": serializer_to_schema(endpoint.serializer_class),
            }
        )
    if result:
        result["items"] = rows
    return {"endpoints": rows, **result}
