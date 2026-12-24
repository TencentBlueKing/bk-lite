import hashlib
import io
import json
from types import SimpleNamespace

import pytest
from django.core import signing

from apps.opspilot.services.python_sandbox import attachments as service


@pytest.fixture
def configured(tmp_path, monkeypatch, mocker):
    monkeypatch.setattr(service, "_POLICIES", tmp_path)
    monkeypatch.setattr(service, "_check_system_path", lambda path: path.lstat())
    base = tmp_path / "17"
    base.mkdir()
    conv = SimpleNamespace(pk=71, channel_id=17, session_id="s1", external_user_id="alice")
    conv.messages = mocker.MagicMock()
    mocker.patch.object(service.ChatAttachment.objects, "filter")
    lookup = mocker.patch("apps.opspilot.models.SkillConversation.objects.filter")
    lookup.return_value.exists.return_value = True

    def grant(owner="alice", team="org", session="s1", channel=17):
        conv.external_user_id, conv.channel_id, conv.session_id = owner, channel, session
        return service.issue_attachment_grant(owner_key=owner, team_id=team, conversation=conv)

    key = hashlib.sha256(json.dumps(["alice", "org", "s1"], separators=(",", ":")).encode()).hexdigest()
    path = base / (key + ".json")
    path.write_text(json.dumps(dict(directory="/var/tmp/documents", files={"sample": "a" * 64})))
    return grant, base, path, lookup


def test_signed_owner_team_session(configured):
    grant, base, _, lookup = configured
    profile = service.resolve_workspace_policy(grant(), "s1")
    assert profile["execution_root"] == str(base / "runtime")
    assert profile["authorized_export"][0].name == "documents"
    lookup.assert_called_once_with(pk=71, channel_id=17, session_id="s1", external_user_id="alice")


@pytest.mark.parametrize("values", [dict(owner="bob"), dict(team="other"), dict(session="s2")])
def test_export_scope(configured, values):
    grant, base, _, _ = configured
    profile = service.resolve_workspace_policy(grant(**values), values.get("session", "s1"))
    assert profile["execution_root"] == str(base / "runtime")
    assert profile.get("authorized_export") is None


def test_unconfigured_channel(configured):
    grant, *_ = configured
    assert service.resolve_workspace_policy(grant(channel=18), "s1") == {}


def test_session_replay(configured):
    grant, *_ = configured
    with pytest.raises(PermissionError):
        service.resolve_workspace_policy(grant(), "s2")


def test_stale_owner(configured):
    grant, _, _, lookup = configured
    lookup.return_value.exists.return_value = False
    with pytest.raises(PermissionError):
        service.resolve_workspace_policy(grant(), "s1")


def test_lost_policy_fails_closed(configured):
    grant, base, file, _ = configured
    signed = grant()
    file.unlink()
    base.rmdir()
    with pytest.raises((PermissionError, FileNotFoundError)):
        service.resolve_workspace_policy(signed, "s1")


def test_tamper_expiration(configured, monkeypatch):
    grant, *_ = configured
    monkeypatch.setattr(signing.time, "time", lambda: 1000)
    token = grant()
    with pytest.raises(signing.BadSignature):
        service.resolve_workspace_policy(token + "x", "s1")
    monkeypatch.setattr(signing.time, "time", lambda: 4700)
    with pytest.raises(signing.SignatureExpired):
        service.resolve_workspace_policy(token, "s1")


def test_no_user_control_over_profile(configured):
    assert service.resolve_workspace_policy(None, "s1") == {}


def test_private_attachment_no_url():
    item = SimpleNamespace(pk=2, original_name="report.csv", size=5, file=SimpleNamespace(open=lambda _: io.BytesIO(b"12345")))
    result = service.local_attachment(item, kind="upload", remaining=20)
    assert result["data"] == b"12345" and "url" not in result
    assert result["id"] == "upload-2"
    item.file = SimpleNamespace(open=lambda _: io.BytesIO(b"12345"))
    with pytest.raises(ValueError):
        service.local_attachment(item, kind="upload", remaining=4)
