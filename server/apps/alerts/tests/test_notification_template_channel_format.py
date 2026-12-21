from types import SimpleNamespace

from apps.system_mgmt.services.notification_channel_pack import _reserved_channel_pack_keys


def _channel(channel_type, config=None):
    return SimpleNamespace(channel_type=channel_type, config=config or {})


def _manifest(delivery, parameter_mode=None):
    capability = SimpleNamespace(delivery=delivery, parameter_mode=parameter_mode)

    class Manifest:
        def get_capability(self, key):
            if key == "notification_channel":
                return capability
            return None

    return Manifest()


def test_email_is_dedicated_body():
    from apps.alerts.notification_templates.channel_format import classify_channel

    assert classify_channel(_channel("email")) == "dedicated_body"


def test_plain_nats_is_excluded_and_managed_nats_is_dedicated_body():
    from apps.alerts.notification_templates.channel_format import classify_channel

    assert classify_channel(_channel("nats", {"method_name": "receive_alert_events"})) == "excluded"
    assert classify_channel(_channel("nats", {"source": "opspilot"})) == "dedicated_body"
    assert classify_channel(_channel("nats", {"source": "workflow"})) == "dedicated_body"


def test_sms_and_voice_are_template_params():
    from apps.alerts.notification_templates.channel_format import classify_channel

    assert classify_channel(_channel("sms", {"provider": "aliyun"})) == "template_params"
    assert classify_channel(_channel("voice", {"provider": "tencent"})) == "template_params"


def test_loaded_packs_follow_delivery_and_unknown_key_is_excluded(monkeypatch):
    from apps.alerts.notification_templates import channel_format

    manifests = {
        "acme_hook": _manifest("body"),
        "acme_sms": _manifest("template", "named"),
    }
    monkeypatch.setattr(channel_format, "notification_manifest", lambda channel_type: manifests.get(channel_type))

    assert channel_format.classify_channel(_channel("acme_hook")) == "generic_body"
    assert channel_format.classify_channel(_channel("acme_sms")) == "template_params"
    assert channel_format.classify_channel(_channel("not_loaded")) == "excluded"


def test_parameter_declaration_reads_cloud_and_pack_rows(monkeypatch):
    from apps.alerts.notification_templates import channel_format

    monkeypatch.setattr(
        channel_format,
        "notification_manifest",
        lambda channel_type: _manifest("template", "named") if channel_type == "acme_sms" else _manifest("template", "ordered"),
    )

    aliyun = _channel("sms", {"provider": "aliyun", "parameters": [{"name": "title"}, {"name": "level"}]})
    tencent = _channel("sms", {"provider": "tencent", "parameters": [{}, {}]})
    empty = _channel("voice", {"provider": "aliyun", "parameters": []})
    named_pack = _channel("acme_sms", {"parameters": [{"name": "code"}, {"name": "minutes"}]})
    ordered_pack = _channel("slotpack", {"parameters": [{}, {}, {}]})

    assert channel_format.parameter_declaration(aliyun) == {"mode": "named", "names": ["title", "level"]}
    assert channel_format.parameter_declaration(tencent) == {"mode": "ordered", "count": 2}
    assert channel_format.parameter_declaration(empty) == {"mode": "named", "names": []}
    assert channel_format.parameter_declaration(named_pack) == {"mode": "named", "names": ["code", "minutes"]}
    assert channel_format.parameter_declaration(ordered_pack) == {"mode": "ordered", "count": 3}


def test_generic_text_is_reserved_pack_key():
    assert "generic_text" in _reserved_channel_pack_keys()
