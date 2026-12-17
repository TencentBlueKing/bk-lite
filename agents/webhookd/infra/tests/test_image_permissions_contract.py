from pathlib import Path
import re


REPO_ROOT = Path(__file__).resolve().parents[4]
WEBHOOKD_DOCKERFILE = REPO_ROOT / "agents" / "webhookd" / "Dockerfile"
TELEGRAF_DOCKERFILE = REPO_ROOT / "agents" / "fusion-collector" / "telegraf" / "Dockerfile"


def _assert_no_world_writable_chmod(text: str, label: str) -> None:
    assert not re.search(r"chmod\b[^\n]*\b0?777\b", text), f"{label} 不应存在 777 权限设置"
    assert not re.search(r"chmod\b[^\n]*[ao]\+[rwx]*w", text), f"{label} 不应存在对其他用户开放写权限的 chmod"


def test_webhookd_dockerfile_tightens_binary_and_script_permissions():
    text = WEBHOOKD_DOCKERFILE.read_text(encoding="utf-8")
    _assert_no_world_writable_chmod(text, "agents/webhookd/Dockerfile")

    expected_bins = [
        "/usr/local/bin/kubectl",
        "/usr/local/bin/webhookd",
        "/usr/local/bin/runc",
        "/usr/local/bin/mc",
        "/usr/local/bin/docker-proxy",
        "/usr/local/bin/docker-init",
        "/usr/local/bin/dockerd",
        "/usr/local/bin/docker-compose",
        "/usr/local/bin/docker",
        "/usr/local/bin/ctr",
        "/usr/local/bin/containerd-shim-runc-v2",
        "/usr/local/bin/containerd",
    ]
    for path in expected_bins:
        assert path in text, f"缺少对 {path} 的权限收敛"

    assert "chown root:root" in text
    assert "chmod 0755" in text
    assert "chown -R root:root /apps" in text
    assert "find /apps -type d -exec chmod 0755 {} +" in text
    assert "find /apps/scripts -type f -exec chmod 0644 {} +" in text
    assert "find /apps/scripts -type f \\( -name '*.sh' -o -name '*.py' \\) -exec chmod 0755 {} +" in text
    assert "install -d -o root -g root -m 0750 /opt/webhookd/compose" in text


def test_telegraf_dockerfile_tightens_program_and_config_permissions():
    text = TELEGRAF_DOCKERFILE.read_text(encoding="utf-8")
    _assert_no_world_writable_chmod(text, "agents/fusion-collector/telegraf/Dockerfile")

    assert "chown -R root:root /apps /etc/supervisor/conf.d/service.conf" in text
    assert "chmod 0755 /apps /apps/telegraf /apps/startup.sh" in text
    assert "chmod 0644 /apps/telegraf.conf /apps/supervisord.conf /etc/supervisor/conf.d/service.conf" in text
    assert "install -d -o telegraf -g telegraf -m 0750 /var/lib/telegraf" in text
    assert "USER telegraf" in text
