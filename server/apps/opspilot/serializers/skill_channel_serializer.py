from django.db import IntegrityError, transaction
from rest_framework import serializers

from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.models import SkillChannel
from apps.opspilot.services.skill_channel_account_association import ASSOCIATION_CHANNEL_TYPES, association_matches_channel
from apps.opspilot.services.skill_channel_feishu import normalize_feishu_channel_config
from apps.opspilot.services.skill_channel_service import copy_usage_team_for_channel
from apps.system_mgmt.models import IMAccountAssociation


def _credential_ready(submitted, stored) -> bool:
    if submitted == "******":
        return isinstance(stored, str) and bool(stored.strip())
    return isinstance(submitted, str) and bool(submitted.strip())


def _validate_aibot_channel_config(serializer, channel_type):
    if channel_type != SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT:
        return
    raw = serializer.initial_data.get("channel_config") if isinstance(serializer.initial_data, dict) else None
    if not isinstance(raw, dict):
        return
    mode = raw.get("connectionMode")
    if mode not in {"webhook", "websocket"}:
        return
    existing = dict(getattr(serializer.instance, "channel_config", None) or {})
    if mode == "websocket":
        submitted = raw.get("websocket") if isinstance(raw.get("websocket"), dict) else {}
        stored = existing.get("websocket") if isinstance(existing.get("websocket"), dict) else {}
        if not _credential_ready(submitted.get("botId"), stored.get("botId")):
            raise serializers.ValidationError({"channel_config": "长连接需要填写 BotID"})
        if not _credential_ready(submitted.get("secret"), stored.get("secret")):
            raise serializers.ValidationError({"channel_config": "长连接需要填写 Secret"})
        return
    submitted = raw.get("webhook") if isinstance(raw.get("webhook"), dict) else {}
    stored = existing.get("webhook") if isinstance(existing.get("webhook"), dict) else {}
    if not _credential_ready(submitted.get("token"), stored.get("token") or existing.get("token")):
        raise serializers.ValidationError({"channel_config": "短连接需要填写 Token"})
    if not _credential_ready(submitted.get("encodingAESKey"), stored.get("encodingAESKey") or existing.get("encodingAESKey")):
        raise serializers.ValidationError({"channel_config": "短连接需要填写 EncodingAESKey"})


def _submitted_feishu_value(submitted, stored, key: str) -> str:
    raw = submitted.get(key)
    if raw == "******":
        raw = stored.get(key)
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def _validate_feishu_channel_config(serializer, channel_type):
    if channel_type != SkillChannelChoices.FEISHU:
        return
    raw = serializer.initial_data.get("channel_config") if isinstance(serializer.initial_data, dict) else None
    if not isinstance(raw, dict) or not raw:
        return
    existing = normalize_feishu_channel_config(getattr(serializer.instance, "channel_config", None))
    submitted = normalize_feishu_channel_config(raw)
    mode = "websocket" if raw.get("connectionMode") == "websocket" else "webhook"
    app_id = _submitted_feishu_value(submitted, existing, "app_id")
    app_secret = _submitted_feishu_value(submitted, existing, "app_secret")
    if mode == "websocket":
        if not app_id:
            raise serializers.ValidationError({"channel_config": "长连接需要填写 App ID"})
        if not app_secret:
            raise serializers.ValidationError({"channel_config": "长连接需要填写 App Secret"})
    elif not _submitted_feishu_value(submitted, existing, "verification_token"):
        raise serializers.ValidationError({"channel_config": "URL 回调需要填写 Verification Token"})
    if not app_id:
        return
    qs = SkillChannel.objects.filter(channel_type=SkillChannelChoices.FEISHU)
    if serializer.instance is not None:
        qs = qs.exclude(pk=serializer.instance.pk)
    for other in qs.only("id", "channel_config"):
        other_id = normalize_feishu_channel_config(other.channel_config).get("app_id") or ""
        if other_id and other_id == app_id:
            raise serializers.ValidationError({"channel_config": "该 App ID 已被发布，重复发布会导致系统混乱"})


def _mask_config(config: dict) -> dict:
    if not isinstance(config, dict):
        return {}
    masked = {}
    for key, value in config.items():
        if isinstance(value, dict):
            masked[key] = _mask_config(value)
        elif any(s in str(key).lower() for s in ("secret", "token", "aes", "password", "key")) and value:
            masked[key] = "******"
        else:
            masked[key] = value
    return masked


def _effective_channel_config(serializer) -> dict:
    existing = dict(getattr(serializer.instance, "channel_config", None) or {})
    raw = serializer.initial_data.get("channel_config") if isinstance(getattr(serializer, "initial_data", None), dict) else None
    if not isinstance(raw, dict):
        return existing
    merged = dict(existing)
    for key, value in raw.items():
        if value == "******":
            continue
        merged[key] = value
    return merged


class SkillChannelSerializer(serializers.ModelSerializer):
    callback_path = serializers.SerializerMethodField()
    channel_config = serializers.SerializerMethodField()
    public_id = serializers.UUIDField(required=False, allow_null=True)
    account_association = serializers.PrimaryKeyRelatedField(
        queryset=IMAccountAssociation.objects.select_related("integration_instance"),
        allow_null=True,
        required=False,
    )

    class Meta:
        model = SkillChannel
        fields = [
            "id",
            "public_id",
            "skill",
            "name",
            "channel_type",
            "account_association",
            "channel_config",
            "enabled",
            "usage_team",
            "callback_path",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "usage_team", "created_at", "updated_at", "callback_path"]

    def get_callback_path(self, instance: SkillChannel) -> str:
        ref = instance.public_id or instance.id
        return f"/api/v1/opspilot/skill_channel/{ref}/{instance.channel_type}/"

    def get_channel_config(self, instance: SkillChannel):
        return _mask_config(instance.channel_config or {})

    def validate_channel_type(self, value):
        valid = {c.value for c in SkillChannelChoices}
        if value not in valid:
            raise serializers.ValidationError(f"不支持的渠道类型: {value}")
        current = getattr(self.instance, "channel_type", None)
        if value == SkillChannelChoices.ENTERPRISE_WECHAT and current != SkillChannelChoices.ENTERPRISE_WECHAT:
            raise serializers.ValidationError("不再支持新建企微应用渠道")
        return value

    def validate(self, attrs):
        skill = attrs.get("skill") or getattr(self.instance, "skill", None)
        channel_type = attrs.get("channel_type") or getattr(self.instance, "channel_type", None)
        if "name" in attrs:
            name = (attrs.get("name") or "").strip()
        else:
            name = (getattr(self.instance, "name", "") or "").strip() if self.instance else ""
        if not name and channel_type:
            name = dict(SkillChannelChoices.choices).get(channel_type, channel_type)
        attrs["name"] = name

        if skill is not None and channel_type:
            qs = SkillChannel.objects.filter(skill=skill, channel_type=channel_type, name=name)
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError({"name": "同一智能体下，同渠道类型不能使用重复名称"})
        _validate_aibot_channel_config(self, channel_type)
        _validate_feishu_channel_config(self, channel_type)
        if channel_type not in ASSOCIATION_CHANNEL_TYPES:
            attrs["account_association"] = None
        else:
            if "account_association" in attrs:
                association = attrs.get("account_association")
            elif self.instance is not None:
                association = self.instance.account_association
            else:
                association = None
            if association is not None and not association_matches_channel(channel_type, _effective_channel_config(self), association):
                raise serializers.ValidationError({"account_association": "账号关联与当前渠道的平台或应用身份不一致"})
        return attrs

    def create(self, validated_data):
        skill = validated_data["skill"]
        raw_config = self.initial_data.get("channel_config") or {}
        if not isinstance(raw_config, dict):
            raw_config = {}
        validated_data["channel_config"] = raw_config
        validated_data["usage_team"] = copy_usage_team_for_channel(skill)
        if not validated_data.get("public_id"):
            validated_data.pop("public_id", None)
        try:
            with transaction.atomic():
                return super().create(validated_data)
        except IntegrityError as exc:
            raise serializers.ValidationError("渠道保存冲突，请重试") from exc

    def update(self, instance, validated_data):
        raw_config = self.initial_data.get("channel_config")
        if isinstance(raw_config, dict):
            merged = dict(instance.channel_config or {})
            for key, value in raw_config.items():
                if value == "******":
                    continue
                if isinstance(value, dict) and isinstance(merged.get(key), dict):
                    nested = dict(merged[key])
                    for nk, nv in value.items():
                        if nv == "******":
                            continue
                        nested[nk] = nv
                    merged[key] = nested
                else:
                    merged[key] = value
            validated_data["channel_config"] = merged
        # usage_team 只读：由 Skill 同步权威源维护
        validated_data.pop("usage_team", None)
        validated_data.pop("public_id", None)
        return super().update(instance, validated_data)
