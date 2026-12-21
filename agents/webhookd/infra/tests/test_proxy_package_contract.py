import base64
import io
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path
from urllib.parse import quote

import pytest

PROXY_SCRIPT = Path(__file__).resolve().parents[1] / "proxy.sh"
BOOTSTRAP_SCRIPT = Path(__file__).resolve().parents[1] / "proxy" / "bootstrap.sh"
SPECIAL_PASSWORD = 'p"a$s@s:w/o\\rd'


@pytest.fixture(scope="module")
def certificate_authority(tmp_path_factory):
    cert_dir = tmp_path_factory.mktemp("proxy-pkg-ca")
    key_path = cert_dir / "ca.key"
    cert_path = cert_dir / "ca.crt"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
            "-days",
            "1",
            "-subj",
            "/CN=proxy-pkg-ca",
        ],
        check=True,
        capture_output=True,
    )
    return key_path, cert_path


def _base_payload(**overrides):
    payload = {
        "node_id": "proxy-pkg",
        "zone_id": "2",
        "zone_name": "proxy-pkg",
        "server_url": "https://server.example.com",
        "nats_username": "admin-user",
        "nats_password": "admin-password",
        "api_token": "token",
        "redis_password": "redis-password",
        "proxy_ip": "10.0.0.8",
        "nats_monitor_username": "monitor",
        "nats_monitor_password": "monitor-password",
        "apm_nats_username": "apm_region_2",
        "apm_nats_password": "apm-password",
        "traefik_web_port": "443",
        "install_path": "/opt/bk-lite/proxy",
    }
    payload.update(overrides)
    return payload


def _v1_payload(**overrides):
    payload = _base_payload(nats_url="tls://hub.example.com:4222")
    payload.update(overrides)
    return payload


def _v2_payload(**overrides):
    payload = _base_payload(
        proxy_package_version=2,
        nats_leaf_url="tls://hub.example.com:7422",
        nats_leaf_username="proxy-leaf",
        nats_leaf_password="leaf-password",
        nats_source_domain="bklite_primary",
        nats_bucket="team_bucket",
        nats_installer_username="installer",
        nats_installer_password="installer-password",
    )
    payload.update(overrides)
    return payload


def _run_proxy(payload, certificate_authority):
    key_path, cert_path = certificate_authority
    env = os.environ | {
        "PROXY_CA_KEY_PATH": str(key_path),
        "PROXY_CA_CERT_PATH": str(cert_path),
    }
    return subprocess.run(
        [str(PROXY_SCRIPT), json.dumps(payload)],
        capture_output=True,
        text=True,
        env=env,
    )


def _success_archive(payload, certificate_authority):
    result = _run_proxy(payload, certificate_authority)
    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout)
    install_script = response["install_script"]
    archive_match = re.search(r'^ARCHIVE="([^"]+)"$', install_script, re.MULTILINE)
    assert archive_match
    archive_bytes = base64.b64decode(archive_match.group(1))
    archive = tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz")
    return response, archive


def _nats_json_field(conf, field):
    values = []
    prefix = f"{field}:"
    for line in conf.splitlines():
        stripped = line.strip().rstrip(",")
        if stripped.startswith(prefix):
            values.append(json.loads(stripped[len(prefix) :].strip()))
    return values


def test_v1_render_uses_legacy_leaf_and_omits_installer(certificate_authority):
    response, archive = _success_archive(_v1_payload(), certificate_authority)
    with archive:
        nats_config = archive.extractfile("./conf/nats/nats.conf").read().decode()
        mirror = json.load(archive.extractfile("./conf/nats/jetstream.json"))
        generated_env = archive.extractfile("./.env").read().decode()
        names = archive.getnames()

    assert "proxy_package_version" not in response
    assert response["status"] == "success"
    assert 'url: "tls://hub.example.com:4222"' in nats_config
    assert "proxy-leaf" not in nats_config
    assert 'user: "installer"' not in nats_config
    assert "$JS.API.STREAM.INFO." not in nats_config
    assert mirror["name"] == mirror["mirror"]["name"] == "OBJ_bklite"
    assert mirror["mirror"]["external"]["api"] == "$JS.bklite.API"
    assert "NATS_OBJECT_STREAM=OBJ_bklite" in generated_env
    assert not any(name.endswith(".template") for name in names)


def test_v2_render_encodes_leaf_credentials_and_installer_account(certificate_authority):
    leaf_user = "proxy-leaf"
    leaf_password = "leaf@p:%"
    response, archive = _success_archive(
        _v2_payload(nats_leaf_username=leaf_user, nats_leaf_password=leaf_password),
        certificate_authority,
    )
    with archive:
        nats_config = archive.extractfile("./conf/nats/nats.conf").read().decode()
        mirror = json.load(archive.extractfile("./conf/nats/jetstream.json"))
        generated_env = archive.extractfile("./.env").read().decode()
        names = archive.getnames()

    encoded = f"tls://{quote(leaf_user, safe='')}:{quote(leaf_password, safe='')}@hub.example.com:7422"
    assert response["proxy_package_version"] == 2
    assert f'url: "{encoded}"' in nats_config
    assert nats_config.count('user: "installer"') == 1
    assert '"installer.progress.>"' in nats_config
    assert '"$JS.API.STREAM.INFO.OBJ_team_bucket"' in nats_config
    assert '"$JS.API.STREAM.MSG.GET.OBJ_team_bucket"' in nats_config
    assert '"$JS.API.DIRECT.GET.OBJ_team_bucket"' in nats_config
    assert '"$JS.API.DIRECT.GET.OBJ_team_bucket.>"' in nats_config
    assert '"$JS.API.CONSUMER.CREATE.OBJ_team_bucket"' in nats_config
    assert '"$JS.API.CONSUMER.CREATE.OBJ_team_bucket.>"' in nats_config
    assert '"$JS.API.CONSUMER.INFO.OBJ_team_bucket.>"' in nats_config
    assert '"$JS.API.CONSUMER.MSG.NEXT.OBJ_team_bucket.>"' in nats_config
    assert '"$JS.API.CONSUMER.DELETE.OBJ_team_bucket.>"' in nats_config
    assert '"$JS.FC.OBJ_team_bucket.>"' in nats_config
    assert mirror["name"] == mirror["mirror"]["name"] == "OBJ_team_bucket"
    assert mirror["mirror"]["external"]["api"] == "$JS.bklite_primary.API"
    assert "NATS_OBJECT_STREAM=OBJ_team_bucket" in generated_env
    assert not any(name.endswith(".template") for name in names)


def test_special_passwords_are_valid_json_strings_in_nats_conf(certificate_authority):
    payload = _v2_payload(
        nats_password=SPECIAL_PASSWORD,
        nats_monitor_password=SPECIAL_PASSWORD,
        apm_nats_password=SPECIAL_PASSWORD,
        nats_installer_password=SPECIAL_PASSWORD,
        nats_leaf_password=SPECIAL_PASSWORD,
    )
    _, archive = _success_archive(payload, certificate_authority)
    with archive:
        nats_config = archive.extractfile("./conf/nats/nats.conf").read().decode()

    passwords = _nats_json_field(nats_config, "password")
    assert passwords
    assert passwords.count(SPECIAL_PASSWORD) >= 4
    encoded_leaf = quote(SPECIAL_PASSWORD, safe="")
    assert f":{encoded_leaf}@" in nats_config


@pytest.mark.parametrize(
    "payload",
    [
        _v1_payload(proxy_package_version=3),
        _v1_payload(proxy_package_version=1),
        _v2_payload(nats_leaf_url="tls://hub.example.com"),
        _v2_payload(nats_leaf_url="nats://hub.example.com:7422"),
        _v2_payload(nats_source_domain="bad domain"),
        _v2_payload(nats_bucket="bad/bucket"),
        _v1_payload(install_path="opt/bk-lite/proxy"),
        _v1_payload(install_path="/opt/bk lite/proxy"),
        _v2_payload(nats_installer_username="admin-user"),
        _v2_payload(nats_installer_username="monitor"),
        _v2_payload(nats_installer_username="apm_region_2"),
    ],
)
def test_invalid_package_inputs_exit_nonzero(payload, certificate_authority):
    result = _run_proxy(payload, certificate_authority)
    assert result.returncode != 0
    assert result.stdout.strip() == ""


def test_package_archive_drops_templates(certificate_authority):
    _, archive = _success_archive(_v2_payload(), certificate_authority)
    with archive:
        names = archive.getnames()
    assert names
    assert not any(Path(name).name.endswith(".template") for name in names)


def test_bootstrap_reads_object_stream_and_force_recreates():
    bootstrap = BOOTSTRAP_SCRIPT.read_text()
    assert "OBJ_bklite" not in bootstrap
    assert "jetstream.json" in bootstrap
    assert "--force-recreate" in bootstrap
    assert "source .env" not in bootstrap
    assert "flock" not in bootstrap
