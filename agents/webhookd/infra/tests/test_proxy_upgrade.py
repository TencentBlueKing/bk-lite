import base64
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

INFRA = Path(__file__).resolve().parents[1]
PAYLOAD = INFRA / "install-proxy-payload.tpl"
BOOTSTRAP = INFRA / "proxy" / "bootstrap.sh"
PROXY_SCRIPT = INFRA / "proxy.sh"
SENTINEL = "SENTINEL_NATS_PASS_9f3a"
MARKER = ".proxy-install"

FAKE_DOCKER = r"""#!/bin/bash
log=${DOCKER_LOG:?}
{
  printf 'PWD=%s' "$PWD"
  for arg in "$@"; do printf ' %s' "$arg"; done
  printf '\n'
} >> "$log"

inject_now() {
  local point=$1
  [ "${INJECT:-}" = "$point" ] || return 0
  if [ "${INJECT_MODE:-fail}" = term ]; then
    kill -TERM "$(cat "$PIDFILE")"
    sleep 1
  elif [ "${INJECT_MODE:-fail}" = int ]; then
    kill -INT "$(cat "$PIDFILE")"
    sleep 1
  fi
  exit 1
}

project_dir=$PWD
prev=
for arg in "$@"; do
  if [ "$prev" = "--project-directory" ]; then
    project_dir=$arg
  fi
  prev=$arg
done
joined=" $* "

if [ "${1:-}" = compose ] && [ "${2:-}" = version ]; then
  [ "${MISSING_COMPOSE:-}" = 1 ] && exit 1
  exit 0
fi

if [[ "$joined" == *" compose "* ]] || [ "${1:-}" = compose ]; then
  if [[ "$joined" == *" config "* ]]; then
    inject_now preflight
    python3 - "$project_dir" << 'PY'
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
env = {}
for line in (root / ".env").read_text().splitlines():
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    env[key.replace("export ", "")] = value.strip().strip("'\"")
user = env.get("NATS_ADMIN_USERNAME", "admin")
password = env.get("NATS_ADMIN_PASSWORD", "x")
port = env.get("TRAEFIK_WEB_PORT", "443")
print(json.dumps({
    "services": {
        "nats-executor": {"environment": {"NATS_URLS": f"tls://{user}:{password}@nats:4222"}},
        "nats": {"image": env.get("DOCKER_IMAGE_NATS", "nats:test")},
        "fusion-collector": {"image": env.get("DOCKER_IMAGE_FUSION_COLLECTOR", "collector:test")},
        "traefik": {"ports": [{"published": port}], "command": [f"--entrypoints.websecure.address=:{port}"]},
    }
}))
PY
    exit 0
  fi
  if [[ "$joined" == *" ps "* ]]; then
    python3 - << 'PY'
import json
services = [
    "nats", "nats-executor", "fusion-collector", "apm-regional-collector",
    "traefik", "stargazer", "redis",
]
for name in services:
    row = {"Service": name, "State": "running", "Health": "healthy" if name == "redis" else "", "ExitCode": 0}
    print(json.dumps(row))
print(json.dumps({"Service": "apm-regional-queue-init", "State": "exited", "Health": "", "ExitCode": 0}))
PY
    exit 0
  fi
  if [[ "$joined" == *" up "* ]]; then
    count_file=${UP_COUNT:?}
    count=0
    [ -f "$count_file" ] && count=$(cat "$count_file")
    count=$((count + 1))
    printf '%s\n' "$count" > "$count_file"
    if [ "${INJECT:-}" = apply ] && [ "$count" -eq 1 ]; then
      inject_now apply
    fi
    exit 0
  fi
  if [[ "$joined" == *" down "* ]]; then
    exit 0
  fi
  exit 0
fi

if [ "${1:-}" = rm ]; then
  exit 0
fi

if [ "${1:-}" = run ]; then
  if [[ "$joined" == *" -t "* ]] || [[ "$joined" == *" -t -c "* ]]; then
    inject_now preflight
    exit 0
  fi
  if [ "${2:-}" = -d ]; then
    printf 'probe-nats\n'
    exit 0
  fi
  if [[ "$joined" == *" --entrypoint curl "* ]] || [[ "$joined" == *" curl "* ]]; then
    printf '200'
    exit 0
  fi
  if [[ "$joined" == *" /tmp/bin "* ]]; then
    exit 0
  fi
  if [[ "$joined" == *"STREAM.CREATE."* ]]; then
    [ -n "${MIRROR_CREATED:-}" ] && touch "$MIRROR_CREATED"
    printf '%s\n' '{"config":{"name":"OBJ_bklite","mirror":{"name":"OBJ_bklite","external":{"api":"$JS.bklite.API"}}}}'
    exit 0
  fi
  if [[ "$joined" == *'$JS.'*'.API.STREAM.INFO.'* ]]; then
    case "${SOURCE_MODE:-ok}" in
      unreachable) exit 1 ;;
      missing) printf '%s\n' '{"error":{"err_code":10059}}' ;;
      *) printf '%s\n' '{"config":{"name":"OBJ_bklite"},"state":{"messages":1}}' ;;
    esac
    exit 0
  fi
  if [[ "$joined" == *'STREAM.INFO.'* ]]; then
    created=${MIRROR_CREATED:-}
    if [ "${LIVE_MIRROR:-missing}" = missing ] && [ ! -f "$created" ]; then
      printf '%s\n' '{"error":{"err_code":10059}}'
      exit 0
    fi
    case "${MIRROR_MODE:-ok}" in
      mismatch)
        printf '%s%s\n' '{"config":{"name":"OBJ_bklite","mirror":{"name":"OBJ_other","external":{"api":"$JS.other.API"}}},' \
          '"mirror":{"lag":0,"error":null}}'
        ;;
      *)
        printf '%s%s\n' '{"config":{"name":"OBJ_bklite","mirror":{"name":"OBJ_bklite","external":{"api":"$JS.bklite.API"}}},' \
          '"mirror":{"lag":0,"error":null},"state":{"messages":1}}'
        ;;
    esac
    exit 0
  fi
  exit 0
fi

exit 0
"""

FAKE_FLOCK = """#!/bin/sh
if [ "${LOCK_BUSY:-}" = 1 ]; then
  exit 1
fi
exit 0
"""

FAKE_MV = r"""#!/bin/bash
/bin/mv "$@"
status=$?
[ $status -eq 0 ] || exit $status
dest=
for dest; do :; done
if [ "${INJECT:-}" = mv_previous ] && [[ "$dest" == *".installing/previous" ]]; then
  if [ "${INJECT_MODE:-fail}" = term ]; then
    kill -TERM "$(cat "$PIDFILE")"
    sleep 1
  elif [ "${INJECT_MODE:-fail}" = int ]; then
    kill -INT "$(cat "$PIDFILE")"
    sleep 1
  fi
  exit 1
fi
if [ "${INJECT:-}" = mv_live ] && [[ "$dest" == "${LIVE_PATH:-}" ]]; then
  if [ "${INJECT_MODE:-fail}" = term ]; then
    kill -TERM "$(cat "$PIDFILE")"
    sleep 1
  elif [ "${INJECT_MODE:-fail}" = int ]; then
    kill -INT "$(cat "$PIDFILE")"
    sleep 1
  fi
  exit 1
fi
exit 0
"""

FAKE_MKDIR = r"""#!/bin/bash
/bin/mkdir "$@"
status=$?
[ $status -eq 0 ] || exit $status
dest=
for dest; do :; done
if [ "${INJECT:-}" = init ] && [[ "$dest" == *".installing" ]]; then
  if [ "${INJECT_MODE:-fail}" = term ]; then
    kill -TERM "$(cat "$PIDFILE")"
    sleep 1
  elif [ "${INJECT_MODE:-fail}" = int ]; then
    kill -INT "$(cat "$PIDFILE")"
    sleep 1
  fi
  exit 1
fi
if [ "${INJECT:-}" = stage ] && [[ "$dest" == *".installing/stage" ]]; then
  if [ "${INJECT_MODE:-fail}" = term ]; then
    kill -TERM "$(cat "$PIDFILE")"
    sleep 1
  elif [ "${INJECT_MODE:-fail}" = int ]; then
    kill -INT "$(cat "$PIDFILE")"
    sleep 1
  fi
  exit 1
fi
exit 0
"""

FAKE_SLEEP = """#!/bin/sh
exit 0
"""

FAKE_DF_FULL = """#!/bin/sh
printf '%s\n' "Filesystem 1024-blocks Used Available Capacity Mounted on"
printf '%s\n' "fake 100 99 1 99% /"
"""


def _bash():
    candidates = [
        "/opt/homebrew/bin/bash",
        "/usr/local/bin/bash",
        shutil.which("bash"),
        "/bin/bash",
    ]
    seen = set()
    for candidate in candidates:
        if not candidate or candidate in seen or not Path(candidate).exists():
            continue
        seen.add(candidate)
        version = subprocess.run(
            [candidate, "-c", "echo ${BASH_VERSINFO[0]}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if version.returncode == 0 and version.stdout.strip().isdigit() and int(version.stdout.strip()) >= 4:
            return candidate
    system = shutil.which("bash") or "/bin/bash"
    probe = subprocess.run(
        [system, "-c", "echo ${BASH_VERSINFO[0]}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0 and probe.stdout.strip() == "3":
        # 目标机是 bash 4+；本机脚本保持 3.2 可运行，便于在无 Homebrew bash 时仍能验收。
        return system
    pytest.skip("找不到可用的 bash，且 macOS bash 3.2 无法运行本测试")


BASH = _bash()


def _write_exec(path, content):
    path.write_text(content)
    path.chmod(0o700)


def _needed_bins():
    names = [
        "awk",
        "base64",
        "basename",
        "cat",
        "chmod",
        "cp",
        "cut",
        "df",
        "dirname",
        "du",
        "env",
        "find",
        "grep",
        "gzip",
        "head",
        "jq",
        "mkdir",
        "mktemp",
        "mv",
        "ps",
        "rm",
        "rmdir",
        "sed",
        "seq",
        "sleep",
        "tar",
        "touch",
        "tr",
        "uname",
        "wc",
        "python3",
    ]
    return names


def _sysbin(tmp_path, omit=()):
    bindir = tmp_path / "sysbin"
    bindir.mkdir(exist_ok=True)
    for name in _needed_bins():
        if name in omit:
            continue
        source = shutil.which(name)
        if source:
            target = bindir / name
            if not target.exists():
                target.symlink_to(source)
    bash_link = bindir / "bash"
    if not bash_link.exists():
        bash_link.symlink_to(BASH)
    return bindir


def _package_env(**overrides):
    values = {
        "DOCKER_IMAGE_NATS": "nats:test",
        "DOCKER_IMAGE_NATS_EXECUTOR": "ex:test",
        "DOCKER_IMAGE_STARGAZER": "sg:test",
        "DOCKER_IMAGE_TRAEFIK": "tf:test",
        "DOCKER_IMAGE_FUSION_COLLECTOR": "collector:test",
        "DOCKER_IMAGE_REDIS": "rd:test",
        "DOCKER_IMAGE_APM_COLLECTOR": "apm:test",
        "DOCKER_IMAGE_APM_QUEUE_INIT": "qi:test",
        "ZONE_ID": "2",
        "ZONE_NAME": "zone",
        "SIDECAR_NODE_ID": "node",
        "SIDECAR_NODE_NAME": "node",
        "SIDECAR_INIT_TOKEN": "token",
        "SERVER_URL": "https://server.example.com",
        "NATS_ADMIN_USERNAME": "admin-user",
        "NATS_ADMIN_PASSWORD": SENTINEL,
        "APM_NATS_USERNAME": "apm",
        "APM_NATS_PASSWORD": "apm-pass",
        "REDIS_PASSWORD": "redis-pass",
        "TRAEFIK_WEB_PORT": "443",
        "NATS_OBJECT_STREAM": "OBJ_bklite",
        "PACKAGE_ONLY": "new-value",
    }
    values.update(overrides)
    return "".join(f"{key}={value}\n" for key, value in values.items())


def _archive_bytes(env_text=None, extra=None):
    env_text = env_text or _package_env()
    files = {
        ".env": env_text,
        "bootstrap.sh": BOOTSTRAP.read_text(),
        "docker-compose.yaml": (INFRA / "proxy" / "docker-compose.yaml").read_text(),
        "conf/nats/nats.conf": "domain: leaf-2\n",
        "conf/nats/jetstream.json": json.dumps({"name": "OBJ_bklite", "mirror": {"name": "OBJ_bklite", "external": {"api": "$JS.bklite.API"}}}),
        "conf/certs/proxy.key": "proxy-key",
        "conf/certs/proxy.crt": "proxy-crt",
        "conf/certs/ca.crt": "ca-crt",
        "conf/traefik/certs/proxy.key": "traefik-key",
        "conf/apm/regional.yaml": "regional: true\n",
    }
    if extra:
        files.update(extra)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, contents in files.items():
            data = contents.encode() if isinstance(contents, str) else contents
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _snapshot(root):
    records = {}
    if not root.exists():
        return records
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        mode = path.lstat().st_mode
        if path.is_symlink():
            records[rel] = ("symlink", os.readlink(path), mode)
        elif path.is_dir():
            records[rel] = ("dir", mode)
        else:
            records[rel] = ("file", path.read_bytes(), mode)
    records["."] = ("dir", root.lstat().st_mode)
    return records


def _prepare_live(live, compose_port="4222"):
    live.mkdir()
    (live / ".env").write_text(
        "NATS_ADMIN_PASSWORD=old-password\n"
        "PACKAGE_ONLY=old-value\n"
        "SITE_VAR=keep-me\n"
        "TRAEFIK_WEB_PORT=443\n"
        "NATS_ADMIN_USERNAME=admin-user\n"
        "DOCKER_IMAGE_NATS=nats:test\n"
        "DOCKER_IMAGE_FUSION_COLLECTOR=collector:test\n"
    )
    compose = (INFRA / "proxy" / "docker-compose.yaml").read_text().replace('"4222:4222"', f'"{compose_port}:4222"')
    (live / "docker-compose.yaml").write_text(compose)
    (live / "docker-compose.override.yaml").write_text("services: {}\n")
    (live / "bin").mkdir()
    (live / "bin" / "collector").write_text("old-bin")
    (live / "conf" / "nats").mkdir(parents=True)
    (live / "conf" / "nats" / "jetstream.json").write_text(
        json.dumps({"name": "OBJ_bklite", "mirror": {"name": "OBJ_bklite", "external": {"api": "$JS.bklite.API"}}})
    )
    (live / "conf" / "nats" / "nats.conf").write_text("old-nats\n")
    (live / "conf" / "certs").mkdir(parents=True)
    (live / "conf" / "certs" / "ca.crt").write_text("old-ca")
    (live / "conf" / "apm").mkdir(parents=True)
    (live / "conf" / "apm" / "regional.yaml").write_text("old-apm\n")
    (live / "bootstrap.sh").write_text(BOOTSTRAP.read_text())


def _install_fakes(tmp_path, omit=()):
    fake = tmp_path / "fakes"
    fake.mkdir()
    _write_exec(fake / "docker", FAKE_DOCKER)
    if "flock" not in omit:
        _write_exec(fake / "flock", FAKE_FLOCK)
    _write_exec(fake / "mv", FAKE_MV)
    _write_exec(fake / "mkdir", FAKE_MKDIR)
    _write_exec(fake / "sleep", FAKE_SLEEP)
    return fake


def _run_install(tmp_path, live, archive=None, extra_env=None, omit_bins=(), omit_fakes=(), df_full=False):
    tmp_path.mkdir(parents=True, exist_ok=True)
    fake_dir = tmp_path / "fakes"
    if fake_dir.exists():
        shutil.rmtree(fake_dir)
    sysbin_dir = tmp_path / "sysbin"
    if sysbin_dir.exists():
        shutil.rmtree(sysbin_dir)
    fake = _install_fakes(tmp_path, omit=omit_fakes)
    if df_full:
        _write_exec(fake / "df", FAKE_DF_FULL)
    sysbin = _sysbin(tmp_path, omit=omit_bins)
    archive = archive or _archive_bytes()
    script = tmp_path / "install.sh"
    script.write_text(
        "#!/bin/bash\nset -euo pipefail\n" f'INSTALL_PATH="{live}"\n' f'ARCHIVE="{base64.b64encode(archive).decode()}"\n' + PAYLOAD.read_text()
    )
    wrapper = tmp_path / "run.sh"
    wrapper.write_text("#!/bin/bash\n" 'echo $$ > "$PIDFILE"\n' f'exec "{BASH}" "$INSTALL_SCRIPT"\n')
    wrapper.chmod(0o700)
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake}{os.pathsep}{sysbin}",
            "PIDFILE": str(tmp_path / "installer.pid"),
            "INSTALL_SCRIPT": str(script),
            "DOCKER_LOG": str(tmp_path / "docker.log"),
            "UP_COUNT": str(tmp_path / "up.count"),
            "LIVE_PATH": str(live),
            "HOME": str(tmp_path),
            "MIRROR_CREATED": str(tmp_path / "mirror.created"),
            "LIVE_MIRROR": "present" if (live / "docker-compose.yaml").exists() else "missing",
        }
    )
    if extra_env:
        env.update(extra_env)
    (tmp_path / "docker.log").write_text("")
    result = subprocess.run(
        [BASH, str(wrapper)],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    result.docker_log = (tmp_path / "docker.log").read_text()
    result.output = result.stdout + result.stderr
    return result


def _assert_no_sentinel(result):
    assert SENTINEL not in result.output
    assert SENTINEL not in result.docker_log


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_fresh_install_succeeds(tmp_path):
    live = tmp_path / "proxy"
    result = _run_install(tmp_path, live)
    assert result.returncode == 0, result.output
    assert live.is_dir()
    assert (live / "docker-compose.override.yaml").exists() is False
    assert not (tmp_path / ".proxy.installing").exists()
    assert not (tmp_path / ".proxy.rollback").exists()
    _assert_no_sentinel(result)


def test_upgrade_keeps_override_site_vars_package_keys_port_and_permissions(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live, compose_port="4223")
    retained = tmp_path / ".proxy.rollback"
    (retained / "previous").mkdir(parents=True)
    (retained / MARKER).touch()
    (retained / "previous" / "stamp").write_text("oldest")
    before = _snapshot(live)

    result = _run_install(tmp_path, live)
    assert result.returncode == 0, result.output
    env_text = (live / ".env").read_text()
    assert "SITE_VAR=keep-me" in env_text
    assert "PACKAGE_ONLY=new-value" in env_text
    assert "PACKAGE_ONLY=old-value" not in env_text
    assert (live / "docker-compose.override.yaml").read_text() == "services: {}\n"
    assert (live / "bin" / "collector").read_text() == "old-bin"
    assert '"4223:4222"' in (live / "docker-compose.yaml").read_text()
    assert _mode(live) == 0o700
    for name in (".env", "conf/nats/nats.conf", "conf/certs/proxy.key", "conf/traefik/certs/proxy.key"):
        assert _mode(live / name) == 0o600
    assert _mode(live / "conf/certs") == 0o711
    assert _mode(live / "conf/certs/ca.crt") == 0o644
    assert _mode(live / "conf/apm/regional.yaml") == 0o644
    assert (retained / "previous" / ".env").read_bytes() == before[".env"][1]
    assert (retained / "previous" / "docker-compose.override.yaml").read_text() == "services: {}\n"
    assert not (retained / "previous" / "stamp").exists()
    _assert_no_sentinel(result)


def test_second_upgrade_replaces_rollback(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    first = _run_install(tmp_path, live)
    assert first.returncode == 0, first.output
    first_previous = (tmp_path / ".proxy.rollback" / "previous" / ".env").read_text()
    (live / "SITE_NOTE").write_text("after-first")
    second_dir = tmp_path / "second"
    second_dir.mkdir()
    second = _run_install(second_dir, live)
    assert second.returncode == 0, second.output
    previous_env = (tmp_path / ".proxy.rollback" / "previous" / ".env").read_text()
    assert previous_env != first_previous or (tmp_path / ".proxy.rollback" / "previous" / "SITE_NOTE").exists()
    assert (tmp_path / ".proxy.rollback" / "previous" / "SITE_NOTE").read_text() == "after-first"
    _assert_no_sentinel(first)
    _assert_no_sentinel(second)


@pytest.mark.parametrize("point", ["init", "stage", "preflight", "mv_previous", "mv_live", "apply"])
@pytest.mark.parametrize("mode", ["fail", "term"])
def test_upgrade_failure_restores_live_bytes(tmp_path, point, mode):
    live = tmp_path / "proxy"
    _prepare_live(live)
    before = _snapshot(live)
    result = _run_install(tmp_path, live, extra_env={"INJECT": point, "INJECT_MODE": mode})
    if mode == "term":
        assert result.returncode == 143, result.output
    else:
        assert result.returncode != 0
    assert _snapshot(live) == before
    if point == "apply":
        assert "compose up -d --force-recreate" in result.docker_log
        assert f"PWD={live}" in result.docker_log
        down_at = result.docker_log.rfind("compose down --remove-orphans")
        assert 0 <= down_at < result.docker_log.rfind("compose up -d --force-recreate")
        assert "compose down -v" not in result.docker_log
    if point in {"init", "stage", "preflight"}:
        assert not (tmp_path / ".proxy.installing").exists()
        retry_dir = tmp_path / "retry"
        retry_dir.mkdir()
        retry = _run_install(retry_dir, live)
        assert retry.returncode == 0, retry.output
    _assert_no_sentinel(result)


def test_sigint_during_apply_exits_130_and_restores_live(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    before = _snapshot(live)
    result = _run_install(tmp_path, live, extra_env={"INJECT": "apply", "INJECT_MODE": "int"})
    assert result.returncode == 130, result.output
    assert _snapshot(live) == before
    assert "compose down --remove-orphans" in result.docker_log
    assert "compose up -d --force-recreate" in result.docker_log
    _assert_no_sentinel(result)


@pytest.mark.parametrize("point", ["init", "stage", "preflight", "mv_live", "apply"])
@pytest.mark.parametrize("mode", ["fail", "term"])
def test_fresh_install_failure_leaves_no_dir_or_service(tmp_path, point, mode):
    live = tmp_path / "proxy"
    result = _run_install(tmp_path, live, extra_env={"INJECT": point, "INJECT_MODE": mode})
    if mode == "term":
        assert result.returncode == 143, result.output
    else:
        assert result.returncode != 0
    assert not live.exists()
    if point == "apply":
        assert "compose down" in result.docker_log
        assert "compose down -v" not in result.docker_log
    _assert_no_sentinel(result)


def test_reject_concurrent_lock(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    before = _snapshot(live)
    result = _run_install(tmp_path, live, extra_env={"LOCK_BUSY": "1"})
    assert result.returncode != 0
    assert _snapshot(live) == before
    _assert_no_sentinel(result)


def test_reject_leftover_transaction_dir(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    leftover = tmp_path / ".proxy.installing"
    leftover.mkdir()
    (leftover / "note").write_text("keep")
    before = _snapshot(live)
    result = _run_install(tmp_path, live)
    assert result.returncode != 0
    assert "人工核查" in result.output
    assert (leftover / "note").read_text() == "keep"
    assert _snapshot(live) == before


def test_reject_symlink_live_and_inner_symlink(tmp_path):
    real = tmp_path / "real"
    _prepare_live(real)
    link = tmp_path / "proxy"
    link.symlink_to(real)
    result = _run_install(tmp_path, link)
    assert result.returncode != 0
    assert real.is_dir()

    live = tmp_path / "proxy2"
    _prepare_live(live)
    (live / "escape").symlink_to(tmp_path)
    before = _snapshot(live)
    nested = tmp_path / "inner"
    nested.mkdir()
    result = _run_install(nested, live)
    assert result.returncode != 0
    assert _snapshot(live) == before


def test_reject_invalid_rollback_dir(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    retained = tmp_path / ".proxy.rollback"
    retained.mkdir()
    before = _snapshot(live)
    result = _run_install(tmp_path, live)
    assert result.returncode != 0
    assert _snapshot(live) == before

    retained.rmdir()
    retained.symlink_to(tmp_path)
    nested = tmp_path / "rb"
    nested.mkdir()
    result = _run_install(nested, live)
    assert result.returncode != 0
    assert _snapshot(live) == before


def test_reject_insufficient_space_before_copy(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    before = _snapshot(live)
    result = _run_install(tmp_path, live, df_full=True)
    assert result.returncode != 0
    assert "空间不足" in result.output
    assert _snapshot(live) == before
    assert not (tmp_path / ".proxy.installing").exists()


def test_reject_multiline_env_without_printing_value(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    secret = "MULTILINE_SECRET_VALUE"
    (live / ".env").write_text(f"NOTE='first\n{secret}\n'\n")
    before = _snapshot(live)
    result = _run_install(tmp_path, live)
    assert result.returncode != 0
    assert secret not in result.output
    assert "第" in result.output
    assert _snapshot(live) == before


def test_reject_missing_compose_jq_flock(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    before = _snapshot(live)

    missing_compose = _run_install(tmp_path / "c", live, extra_env={"MISSING_COMPOSE": "1"})
    assert missing_compose.returncode != 0
    assert _snapshot(live) == before

    missing_jq = _run_install(tmp_path / "j", live, omit_bins=("jq",))
    assert missing_jq.returncode != 0
    assert _snapshot(live) == before

    missing_flock = _run_install(tmp_path / "f", live, omit_fakes=("flock",), omit_bins=("flock",))
    assert missing_flock.returncode != 0
    assert _snapshot(live) == before


def test_preflight_failures_do_not_switch(tmp_path):
    live = tmp_path / "proxy"
    _prepare_live(live)
    before = _snapshot(live)

    unreachable = _run_install(tmp_path / "u", live, extra_env={"SOURCE_MODE": "unreachable"})
    assert unreachable.returncode != 0
    assert _snapshot(live) == before
    assert "up -d --force-recreate" not in unreachable.docker_log

    missing = _run_install(tmp_path / "m", live, extra_env={"SOURCE_MODE": "missing"})
    assert missing.returncode != 0
    assert _snapshot(live) == before

    mismatch = _run_install(tmp_path / "x", live, extra_env={"MIRROR_MODE": "mismatch"})
    assert mismatch.returncode != 0
    assert _snapshot(live) == before
    _assert_no_sentinel(unreachable)
    _assert_no_sentinel(missing)
    _assert_no_sentinel(mismatch)


@pytest.fixture(scope="module")
def certificate_authority(tmp_path_factory):
    cert_dir = tmp_path_factory.mktemp("proxy-upgrade-ca")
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
            "/CN=proxy-upgrade-ca",
        ],
        check=True,
        capture_output=True,
    )
    return key_path, cert_path


def test_proxy_sh_install_script_keeps_header_and_payload(certificate_authority):
    key_path, cert_path = certificate_authority
    payload = {
        "node_id": "proxy-up",
        "zone_id": "2",
        "zone_name": "proxy-up",
        "server_url": "https://server.example.com",
        "nats_url": "tls://hub.example.com:4222",
        "nats_username": "admin-user",
        "nats_password": SENTINEL,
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
    result = subprocess.run(
        [str(PROXY_SCRIPT), json.dumps(payload)],
        capture_output=True,
        text=True,
        env=os.environ | {"PROXY_CA_KEY_PATH": str(key_path), "PROXY_CA_CERT_PATH": str(cert_path)},
    )
    assert result.returncode == 0, result.stderr
    script = json.loads(result.stdout)["install_script"]
    assert re.search(r'^ARCHIVE="([^"]+)"$', script, re.MULTILINE)
    assert PAYLOAD.read_text().rstrip("\n") in script
    archive = base64.b64decode(re.search(r'^ARCHIVE="([^"]+)"$', script, re.MULTILINE).group(1))
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as package:
        bootstrap = package.extractfile("./bootstrap.sh").read().decode()
    assert "source .env" not in bootstrap
    assert "-e NATS_USER" in bootstrap
