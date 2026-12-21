import json

from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.http import JsonResponse
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.loader import LanguageLoader
from apps.system_mgmt.models import Channel, ChannelChoices, SystemSettings, User
from apps.system_mgmt.serializers.system_settings_serializer import SystemSettingsSerializer
from apps.system_mgmt.utils.i18n import resolve_system_mgmt_language, system_mgmt_request_message
from apps.system_mgmt.utils.operation_log_utils import log_operation
from apps.system_mgmt.utils.otp_settings import DEFAULT_OTP_RECOMMENDED_APPS, default_otp_whitelist_value, parse_otp_recommended_apps
from apps.system_mgmt.utils.password_validator import PasswordValidator
from apps.system_mgmt.utils.password_vault import encrypt_for_vault
from apps.system_mgmt.utils.pwd_policy_cache import invalidate_pwd_policy_cache as _invalidate_pwd_policy_cache


class SystemSettingsViewSet(viewsets.ModelViewSet):
    queryset = SystemSettings.objects.all()
    serializer_class = SystemSettingsSerializer

    PORTAL_BRANDING_KEYS = ("portal_name", "portal_logo_url", "portal_favicon_url")
    PORTAL_SETTING_DEFAULTS = {
        "portal_name": "BlueKing Lite",
        "portal_logo_url": "",
        "portal_favicon_url": "",
        "watermark_enabled": "0",
        "watermark_text": "BlueKing Lite · ${username} · ${date}",
    }
    SENSITIVE_INFO_SETTING_DEFAULTS = {
        "sensitive_info_protection_enabled": "0",
        "sensitive_info_types": "email,phone",
    }
    INITIAL_PASSWORD_HASH_KEY = "user_create_initial_password_hash"
    INITIAL_PASSWORD_ENCRYPTED_KEY = "user_create_initial_password_encrypted"
    INITIAL_PASSWORD_INPUT_KEY = "user_create_initial_password"
    INITIAL_PASSWORD_MODE_KEY = "user_create_initial_password_mode"
    INITIAL_PASSWORD_RANDOM_EMAIL_CHANNEL_ID_KEY = "user_create_initial_password_random_email_channel_id"
    INITIAL_PASSWORD_DEFAULTS = {
        INITIAL_PASSWORD_HASH_KEY: "",
        INITIAL_PASSWORD_ENCRYPTED_KEY: "",
        INITIAL_PASSWORD_MODE_KEY: "none",
        INITIAL_PASSWORD_RANDOM_EMAIL_CHANNEL_ID_KEY: "",
    }
    INITIAL_PASSWORD_MODES = ("fixed", "random", "none")
    POLICY_REENTRY_KEYS = {
        "pwd_set_min_length",
        "pwd_set_max_length",
        "pwd_set_required_char_types",
    }

    def _get_initial_password_email_channel(self, request, channel_id_raw):
        """返回有效的邮件通道；初始密码启用时这是必填配置。"""
        channel_id_str = str(channel_id_raw or "").strip()
        if not channel_id_str:
            return None, system_mgmt_request_message(request, "error.initial_password_email_channel_required_when_enabled")
        try:
            channel = Channel.objects.get(id=int(channel_id_str))
        except (Channel.DoesNotExist, ValueError, TypeError):
            return None, system_mgmt_request_message(request, "error.email_channel_missing", channel_id=channel_id_str)
        if channel.channel_type != ChannelChoices.EMAIL:
            return None, system_mgmt_request_message(request, "error.channel_not_email", channel_id=channel_id_str)
        return channel, None

    def _ensure_portal_settings(self):
        default_settings = {
            **self.PORTAL_SETTING_DEFAULTS,
            **self.SENSITIVE_INFO_SETTING_DEFAULTS,
            **self.INITIAL_PASSWORD_DEFAULTS,
            "otp_recommended_apps": DEFAULT_OTP_RECOMMENDED_APPS,
            "otp_whitelist": default_otp_whitelist_value(),
            "cmdb_collect_source_stale_days": "7",
        }
        existing_keys = set(SystemSettings.objects.filter(key__in=default_settings.keys()).values_list("key", flat=True))
        missing_settings = [SystemSettings(key=key, value=value) for key, value in default_settings.items() if key not in existing_keys]
        if missing_settings:
            SystemSettings.objects.bulk_create(missing_settings, ignore_conflicts=True)

    @HasPermission("security_settings-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("security_settings-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("security_settings-Edit")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("security_settings-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @HasPermission("security_settings-Edit")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    @HasPermission("security_settings-Edit")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @action(methods=["GET"], detail=False)
    @HasPermission("security_settings-View")
    def get_sys_set(self, request):
        self._ensure_portal_settings()
        SystemSettings.objects.get_or_create(key="enable_gm_transport", defaults={"value": "0"})
        settings = dict(SystemSettings.objects.all().values_list("key", "value"))
        settings.pop("user_create_initial_password_enabled", None)
        password_hash = settings.pop(self.INITIAL_PASSWORD_HASH_KEY, "")
        settings.pop(self.INITIAL_PASSWORD_ENCRYPTED_KEY, "")
        settings["user_create_initial_password_configured"] = "1" if password_hash else "0"
        mode = settings.get(self.INITIAL_PASSWORD_MODE_KEY, "none")
        settings.setdefault(self.INITIAL_PASSWORD_MODE_KEY, mode)
        return JsonResponse({"result": True, "data": settings})

    @action(methods=["GET"], detail=False, permission_classes=[AllowAny])
    def public_portal_branding(self, request):
        self._ensure_portal_settings()
        branding_settings = SystemSettings.objects.filter(key__in=self.PORTAL_BRANDING_KEYS).values_list("key", "value")
        return JsonResponse({"result": True, "data": dict(branding_settings)})

    @action(methods=["POST"], detail=False)
    @HasPermission("security_settings-Edit")
    def update_sys_set(self, request):  # noqa: C901
        kwargs = dict(request.data)
        kwargs.pop("user_create_initial_password_enabled", None)
        initial_password = kwargs.pop(self.INITIAL_PASSWORD_INPUT_KEY, None)
        if isinstance(initial_password, list):
            initial_password = initial_password[-1] if initial_password else None

        current_settings = dict(SystemSettings.objects.values_list("key", "value"))
        if "otp_recommended_apps" in kwargs:
            kwargs["otp_recommended_apps"] = ",".join(parse_otp_recommended_apps(kwargs["otp_recommended_apps"]))
        enable_otp = str(kwargs.get("enable_otp", current_settings.get("enable_otp", "0")))
        if enable_otp == "1":
            apps_value = kwargs["otp_recommended_apps"] if "otp_recommended_apps" in kwargs else current_settings.get("otp_recommended_apps", "")
            if not parse_otp_recommended_apps(apps_value):
                return JsonResponse(
                    {"result": False, "message": system_mgmt_request_message(request, "error.otp_recommended_apps_required")},
                    status=400,
                )
        if "otp_whitelist" in kwargs:
            raw_whitelist = kwargs["otp_whitelist"]
            if isinstance(raw_whitelist, str):
                try:
                    raw_whitelist = json.loads(raw_whitelist)
                except json.JSONDecodeError:
                    raw_whitelist = None
            if not isinstance(raw_whitelist, list) or any(isinstance(item, bool) for item in raw_whitelist):
                return JsonResponse(
                    {"result": False, "message": system_mgmt_request_message(request, "error.otp_whitelist_must_be_user_ids")},
                    status=400,
                )
            try:
                whitelist = [int(item) for item in raw_whitelist]
            except (TypeError, ValueError):
                return JsonResponse(
                    {"result": False, "message": system_mgmt_request_message(request, "error.otp_whitelist_must_be_user_ids")},
                    status=400,
                )
            if len(set(whitelist)) != len(whitelist):
                return JsonResponse(
                    {"result": False, "message": system_mgmt_request_message(request, "error.otp_whitelist_duplicate_user_ids")},
                    status=400,
                )
            if User.objects.filter(id__in=whitelist).count() != len(whitelist):
                return JsonResponse(
                    {"result": False, "message": system_mgmt_request_message(request, "error.otp_whitelist_unknown_user")},
                    status=400,
                )
            kwargs["otp_whitelist"] = json.dumps(whitelist)
        current_mode = current_settings.get(self.INITIAL_PASSWORD_MODE_KEY, "none")
        if self.INITIAL_PASSWORD_MODE_KEY in kwargs:
            requested_mode = str(kwargs[self.INITIAL_PASSWORD_MODE_KEY])
            if requested_mode not in self.INITIAL_PASSWORD_MODES:
                return JsonResponse(
                    {
                        "result": False,
                        "message": system_mgmt_request_message(
                            request,
                            "error.initial_password_mode_invalid",
                            mode=requested_mode,
                        ),
                    },
                    status=400,
                )
            current_mode = requested_mode

        # fixed + enabled:旧行为(单一固定密码 hash)。
        # random:每次创建本地用户生成随机密码,通过 email 通道告知。
        # none:本地用户创建时不设本地密码(走 make_password(None) sentinel)。
        if current_mode != "fixed":
            # 切到 random/none 时,显式清空历史 hash,避免旧 hash 被误读。
            kwargs[self.INITIAL_PASSWORD_HASH_KEY] = ""
            kwargs[self.INITIAL_PASSWORD_ENCRYPTED_KEY] = ""
        policy_changed = any(key in kwargs and str(kwargs[key]) != current_settings.get(key) for key in self.POLICY_REENTRY_KEYS)

        effective_policy = PasswordValidator.get_password_settings()
        try:
            if "pwd_set_min_length" in kwargs:
                effective_policy["min_length"] = int(kwargs["pwd_set_min_length"])
            if "pwd_set_max_length" in kwargs:
                effective_policy["max_length"] = int(kwargs["pwd_set_max_length"])
            if "pwd_set_required_char_types" in kwargs:
                effective_policy["required_char_types"] = [
                    item.strip() for item in str(kwargs["pwd_set_required_char_types"]).split(",") if item.strip()
                ]
        except (TypeError, ValueError):
            return JsonResponse(
                {"result": False, "message": system_mgmt_request_message(request, "error.password_policy_invalid")},
                status=400,
            )

        if current_mode == "fixed":
            if policy_changed and not initial_password:
                return JsonResponse(
                    {"result": False, "message": system_mgmt_request_message(request, "error.initial_password_reset_required")},
                    status=400,
                )
            if initial_password:
                is_valid, error_message = PasswordValidator.validate_password_with_config(initial_password, effective_policy)
                if not is_valid:
                    return JsonResponse({"result": False, "message": error_message}, status=400)
            if not initial_password and not current_settings.get(self.INITIAL_PASSWORD_HASH_KEY):
                return JsonResponse(
                    {"result": False, "message": system_mgmt_request_message(request, "error.initial_password_required")},
                    status=400,
                )
            if initial_password:
                kwargs[self.INITIAL_PASSWORD_HASH_KEY] = make_password(initial_password)
                kwargs[self.INITIAL_PASSWORD_ENCRYPTED_KEY] = encrypt_for_vault(initial_password)

        initial_password_active = current_mode in ("fixed", "random")
        if initial_password_active:
            channel_id_raw = kwargs.get(
                self.INITIAL_PASSWORD_RANDOM_EMAIL_CHANNEL_ID_KEY,
                current_settings.get(self.INITIAL_PASSWORD_RANDOM_EMAIL_CHANNEL_ID_KEY, ""),
            )
            channel, channel_error = self._get_initial_password_email_channel(request, channel_id_raw)
            if channel_error:
                return JsonResponse({"result": False, "message": channel_error}, status=400)
            kwargs[self.INITIAL_PASSWORD_RANDOM_EMAIL_CHANNEL_ID_KEY] = str(channel.id)
        else:
            kwargs[self.INITIAL_PASSWORD_RANDOM_EMAIL_CHANNEL_ID_KEY] = ""

        kwargs[self.INITIAL_PASSWORD_MODE_KEY] = current_mode

        if str(kwargs.get("enable_gm_transport", "")) == "1" and str(current_settings.get("enable_gm_transport", "0")) != "1":
            try:
                from apps.core.enterprise.gm_transport import self_check_failure
            except ImportError:
                locale = resolve_system_mgmt_language(getattr(getattr(request, "user", None), "locale", None))
                message = LanguageLoader(app="core", default_lang=locale).get("error.system_error") or "system_error"
                return JsonResponse({"result": False, "message": message}, status=400)
            failure = self_check_failure()
            if failure:
                locale = resolve_system_mgmt_language(getattr(getattr(request, "user", None), "locale", None))
                message = LanguageLoader(app="core", default_lang=locale).get(f"error.{failure}") or failure
                return JsonResponse({"result": False, "message": message, "code": failure}, status=400)

        with transaction.atomic():
            existing_settings = list(SystemSettings.objects.filter(key__in=list(kwargs.keys())))
            existing_keys = {item.key for item in existing_settings}

            for item in existing_settings:
                item.value = kwargs.get(item.key, item.value)

            if existing_settings:
                SystemSettings.objects.bulk_update(existing_settings, ["value"])

            missing_settings = [SystemSettings(key=key, value=value) for key, value in kwargs.items() if key not in existing_keys]
            if missing_settings:
                SystemSettings.objects.bulk_create(missing_settings)

        # 若密码策略相关配置被更新，清除 login 路径缓存（确保新策略立即生效）
        if any(k.startswith("pwd_set_") for k in kwargs):
            _invalidate_pwd_policy_cache()

        # 记录操作日志
        updated_keys = list(kwargs.keys())
        log_operation(
            request,
            "update",
            "system-manager",
            f"编辑系统设置: {', '.join(updated_keys)}",
            target_type="system_settings",
            target_name=", ".join(updated_keys),
            outcome="success",
        )

        return JsonResponse({"result": True})

    @action(methods=["GET"], detail=False)
    @HasPermission("security_settings-View")
    def get_password_settings(self, request):
        """
        获取密码策略配置

        返回所有 pwd_set_ 开头的配置项，包括：
        - pwd_set_min_length: 密码最小长度
        - pwd_set_max_length: 密码最大长度
        - pwd_set_required_char_types: 必须包含的字符类型（逗号分隔：uppercase,lowercase,digit,special）
        - pwd_set_validity_period: 密码有效期周期(天)
        - pwd_set_max_retry_count: 密码试错次数
        - pwd_set_lock_duration: 密码试错锁定时长(秒)
        - pwd_set_expiry_reminder_days: 密码过期提醒提前天数
        """
        password_settings = SystemSettings.objects.filter(key__startswith="pwd_set_").values("key", "value")

        # 转换为字典格式
        settings_dict = {item["key"]: item["value"] for item in password_settings}

        locale = getattr(getattr(request, "user", None), "locale", "zh-Hans") or "zh-Hans"
        policy_description = PasswordValidator.get_password_policy_description(locale=locale)

        return JsonResponse({"result": True, "data": {"settings": settings_dict, "policy_description": policy_description}})

    @action(methods=["GET"], detail=False, url_path="password_policy")
    def password_policy(self, request):
        """已登录用户改密时读取长度和字符类型。不返回其余系统设置。"""
        config = PasswordValidator.get_password_settings()
        required_types = config.get("required_char_types") or []
        return JsonResponse(
            {
                "result": True,
                "data": {
                    "pwd_set_min_length": str(config["min_length"]),
                    "pwd_set_max_length": str(config["max_length"]),
                    "pwd_set_required_char_types": ",".join(required_types),
                },
            }
        )
