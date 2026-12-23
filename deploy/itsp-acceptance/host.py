"""隔离机、二进制、Compose 项目和审批镜像的前置检查。"""

import hashlib
import json
import os
import platform
import re
import shutil
import socket
from pathlib import Path
from urllib.parse import urlsplit

import images
from runtime import HERE, command, require


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def config(path):
    cfg = json.loads(Path(path).read_text())
    require(cfg.keys() == json.loads((HERE / "config.example.json").read_text()).keys(), "配置字段不符")
    require(cfg["run_id"] != "CHANGE-ME" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{4,39}", cfg["run_id"]), "轮次名无效")
    require(cfg["host"] and cfg["restore_host"] and cfg["host"] != cfg["restore_host"], "必须分开演练与恢复主机")
    require(re.fullmatch("[0-9a-f]{64}", cfg["wxc_sha256"]), "缺少批准的 WXC 摘要")
    for key in ("dir", "work", "wxc"):
        path = Path(cfg[key])
        require(path.is_absolute() and path != Path("/") and str(path.resolve()) == cfg[key], "路径必须是规范绝对路径")
    live, work = Path(cfg["dir"]), Path(cfg["work"])
    require(not live.is_relative_to(work) and not work.is_relative_to(live), "部署与验收目录须分开")
    require(type(cfg["min_free_gib"]) is int and cfg["min_free_gib"] > 0, "请指定本轮所需空闲空间")
    require(type(cfg["soak_seconds"]) is int and cfg["soak_seconds"] >= 1800, "观察至少 1800 秒")
    require(re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?", cfg["base_url"]), "仅接受隔离 HTTPS 根地址")
    return cfg


def version(value):
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", value)
    require(match, "无法判定 Docker 或 Compose 版本")
    return tuple(map(int, match.groups()))


def local_site(name):
    addresses = json.loads(command(["ip", "-j", "address", "show"]))
    local = {info["local"] for adapter in addresses for info in adapter.get("addr_info", [])}
    resolved = {entry[4][0] for entry in socket.getaddrinfo(name, None, type=socket.SOCK_STREAM)}
    require(resolved and resolved <= local, "站点必须仅解析至本机，检查主机及恢复副本 DNS")


def installation(path, *, opened):
    common = (path / "common.env").read_text().splitlines()
    sources = [s for s in common if re.search(r"\bOFFLINE_IMAGES_(?:PATH|TAR)=", s)]
    require(sources in ([], ["export OFFLINE_IMAGES_PATH=./images"]), "禁止另行指定离线来源")
    keys = ("FLOWABLE_USER", "FLOWABLE_PASSWORD", "FLOWABLE_DB_PASSWORD")
    saved = dict(s[7:].split("=", 1) for s in common if s.startswith(tuple(f"export {k}=" for k in keys)))
    if saved or opened or "export ITSP_ENABLED=true" in common:
        require(
            re.fullmatch(r"[a-zA-Z0-9_-]+", saved.get(keys[0], ""))
            and all(re.fullmatch(r"[a-zA-Z0-9_-]{32,}", saved.get(k, "")) for k in keys[1:])
            and saved[keys[1]] != saved[keys[2]],
            "原 Flowable 独立凭据缺失或无效，请从恢复点核查",
        )
    fields = ("WEB_BASE_URL", "HOST_IP", "TRAEFIK_WEB_PORT", "DB_HOST", "DB_ENGINE", "DB_USER", "DB_NAME", "POSTGRES_USERNAME")
    env = dict(line.split("=", 1) for line in (path / ".env").read_text().splitlines() if line.startswith(tuple(k + "=" for k in fields)))
    require(
        env.get("DB_HOST") == "postgres" and env.get("DB_ENGINE") == "postgresql" and all(env.get(k) != "bklite_flowable" for k in fields[5:]),
        "须使用内置 PostgreSQL，保留引擎库名和角色",
    )
    return {key: env[key] for key in fields[:3] if key in env}


def check_host(cfg, *, clone=False, opened=False):
    require(platform.system() == "Linux" and platform.machine() in ("x86_64", "amd64"), "仅限 Linux amd64")
    require(socket.gethostname() == cfg["restore_host" if clone else "host"], "当前主机与本阶段不符")
    require(not os.getenv("DOCKER_HOST") and os.getenv("DOCKER_CONTEXT", "default") == "default", "禁止远程 Docker")
    endpoint = images._docker("context", "inspect", "default", "--format", "{{.Endpoints.docker.Host}}")
    require(endpoint in ("unix:///var/run/docker.sock", "unix:///run/docker.sock"), "需要本机标准 Docker socket")
    require(os.geteuid() == 0 and os.access(cfg["wxc"], os.X_OK), "WXC 需要本机 root 和可执行文件")
    require(version(images._docker("version", "--format", "{{.Server.Version}}")) >= (20, 10, 23), "Docker 版本过低")
    require(version(images._docker("compose", "version", "--short")) >= (2, 27, 0), "Compose 版本过低")
    require(hashlib.sha256(Path(cfg["wxc"]).read_bytes()).hexdigest() == cfg["wxc_sha256"], "WXC 摘要不符")
    path = Path(cfg["dir"])
    for target in (path, cfg["work"], images._docker("info", "--format", "{{.DockerRootDir}}")):
        require(shutil.disk_usage(target).free >= cfg["min_free_gib"] * 2**30, "空闲空间低于本轮预算")
    require((path / "bootstrap.sh").is_file() and not (path / "ha.env").exists(), "仅支持原 WXC 单机部署")
    extras = [
        entry
        for entry in path.iterdir()
        if re.fullmatch(r"(?:docker-)?compose(?:\.override)?\.ya?ml", entry.name) and entry.name != "docker-compose.yaml"
    ]
    require(not extras, "存在额外的 Compose 或覆盖文件")
    require(not (path / "images").exists(), "请在演练前隔离部署目录中的 images 目录，防止覆盖已核准镜像")
    env = installation(path, opened=opened)
    site = urlsplit(env.get("WEB_BASE_URL") or f'https://{env["HOST_IP"]}:{env["TRAEFIK_WEB_PORT"]}')
    target = urlsplit(cfg["base_url"])
    require(site.scheme == "https" and site.hostname == target.hostname and (site.port or 443) == (target.port or 443), "验收站点与部署入口不符")
    local_site(target.hostname)
    return env


def wxc(cfg, *args):
    command([cfg["wxc"], "compose", "deploy", "--offline", "--yes", *args], timeout=1800)


def render(cfg, env):
    root = Path(cfg["work"]) / cfg["run_id"]
    for ref in json.loads((HERE / "example-images.json").read_text()):
        if ref.endswith(("/alpine/openssl:3.5.4", "/natsio/nats-box:latest", "/fusion-collector:latest")):
            require(images._docker("image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", ref) == "linux/amd64", "缺少渲染辅助镜像或平台不符")
    for mode, flag in (("off", "--no-itsp"), ("on", "--itsp")):
        dest = root / mode
        require(not dest.exists(), "渲染目录已存在，请先核实本轮产物")
        wxc(cfg, "--render-only", "--target-arch", "amd64", "--out", str(dest), "--host-ip", env["HOST_IP"], "--port", env["TRAEFIK_WEB_PORT"], flag)
    return {"rendered": ["off", "on"]}


def lock(cfg, mode, records, *, stage=False):
    path = Path(cfg["dir"])
    root = Path(cfg["work"]) / cfg["run_id"]
    approved = json.loads((root / f"{mode}.json").read_text())
    if "baseline" in records and mode == "legacy":
        require(digest(approved) == records["baseline"]["lock"], "基线清单已变")
    if "preflight" in records and mode != "legacy":
        require(digest(approved) == records["preflight"][mode], "候选清单已变")
    images.image_lock(mode, root / mode if stage else path, path, "amd64", expected=approved)
    return approved


def compare_locks(old, off, on):
    require(old.keys() == off.keys(), "基线与渲染服务不一致，请核实扩展组件")
    require(off == {k: v for k, v in on.items() if k not in ("platform/flowable", "platform/flowable-db")}, "候选两态除 Flowable 外镜像不一致")
    require({k: v for k, v in old.items() if k.startswith("legacy/")} == {k: v for k, v in on.items() if k.startswith("legacy/")}, "旧版独立镜像发生变化")
    for name in ("platform/server", "platform/web"):
        require(old[name]["id"] != off[name]["id"], "主干和候选 Server、Web 必须各自区分")


def preflight(cfg, records):
    path = Path(cfg["dir"])
    root = Path(cfg["work"]) / cfg["run_id"]
    old = json.loads((root / "legacy.json").read_text())
    require(digest(old) == records["baseline"]["lock"], "基线清单已变")
    images.verify_running(old, path, path)
    for image_id in {v["id"] for v in old["images"].values()}:
        require(images._docker("image", "inspect", "--format", "{{.Id}}", image_id) == image_id, "缺少可回退的主干镜像")
    off, on = (lock(cfg, name, records, stage=True) for name in ("off", "on"))
    compare_locks(old["images"], off["images"], on["images"])
    for flags in ((), ("--itsp",), ("--no-itsp",)):
        wxc(cfg, "--dir", str(path), "--dry-run", *flags)
    return {"off": digest(off), "on": digest(on)}
