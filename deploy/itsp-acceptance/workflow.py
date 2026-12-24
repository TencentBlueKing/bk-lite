"""双开验收顺序。把写操作和后置校验拆开，网络中断后绝不自动重放。"""

import os
import threading
import time
from pathlib import Path
from statistics import median

import host
import images
import probes
from runtime import Blocked, Discrepancy, command, inspect_server, p95, require, runtime, sample, soak

STEPS = {
    "baseline": "legacy",
    "render": "legacy",
    "preflight": "legacy",
    "upgrade": "off",
    "enable": "on",
    "create": "on",
    "checkpoint": "on",
    "inherit": "on",
    "outage": "on",
    "disable": "off",
    "reopen": "on",
    "soak": "on",
    "finish": "on",
}
DEPLOY = {"upgrade": [], "enable": ["--itsp"], "inherit": [], "disable": ["--no-itsp"], "reopen": ["--itsp"]}
EXTRA = {"bench-legacy": "baseline", "bench-off": "upgrade", "bench-on": "checkpoint", "batch": "checkpoint"}
WRITES = set(DEPLOY) | set(EXTRA) | {"render", "create", "outage", "finish", "resume"}
SNAPSHOTS = {"upgrade", "disable"}
RESTORES = {"restore-legacy": ("baseline", "upgrade"), "restore": ("checkpoint", "disable")}


def until(check, seconds):
    end = time.monotonic() + seconds
    while True:
        try:
            return check()
        except Discrepancy:
            raise
        except (Blocked, ValueError, probes.ProbeError):
            if time.monotonic() + 3 > end:
                raise
            time.sleep(3)


def old_matches(current, baseline):
    require(current["legacy_sha256"] == baseline["http"]["legacy_sha256"], "旧单摘要变化")


def compare_ledger(current, records):
    if "baseline" in records:
        before = records["baseline"]["ledger"]
        require(all(before[k] == current[k] for k in ("legacy", "legacy_role")), "旧应用或用户角色已被替换")
    if "ticket" in current and "checkpoint" in records:
        saved = records["checkpoint"]["ledger"]
        changing = ("receipts", "state") if current["state"] == "done" else ()
        require(all(current[k] == saved[k] for k in saved if k not in changing), "实例、任务、草稿、附件或回执与检查点不符")


def read_state(cfg, records, step, *, wait=False):
    path, url = Path(cfg["dir"]), cfg["base_url"]
    mode = STEPS[step]
    approved = host.lock(cfg, mode, records)
    sn = records.get("create", {}).get("sn") if mode == "on" else None
    if sn:
        os.environ["ITSP_TICKET_SN"] = sn
    else:
        os.environ.pop("ITSP_TICKET_SN", None)

    def ready():
        live = images.verify_running(approved, path, path)
        probes.available(url, mode)
        return live

    live = until(ready, 120) if wait else images.verify_running(approved, path, path)
    if step == "enable":
        http = {**probes.legacy(url), **probes.readiness(url)}
    else:
        http = probes.probe(url, mode)
    if "baseline" in records:
        old_matches(http, records["baseline"])

    def verify():
        return runtime(live, "done" if step == "finish" else mode, sn)

    facts = until(verify, 90) if wait else verify()
    compare_ledger(facts["ledger"], records)
    return {"lock": host.digest(approved), "http": http, "containers": live, **facts}


def quiesce(live):
    inspect_server(live, "schedules('pause')")
    for _ in range(2):
        until(lambda: runtime(live, "on", action="drain"), 90)


def deploy(cfg, step, live, baseline):
    # WXC 会重建共享服务。同步记录旧入口和旧网关的采样中断，不把部署后恢复计作全程可用。
    stopped = threading.Event()
    events = []

    def observe():
        while not stopped.is_set():
            tick = time.monotonic()
            status = probes.continuity(cfg["base_url"], baseline["http"]["legacy_sha256"])
            events.append({"at": round(tick - start, 2), **status})
            stopped.wait(5)

    if step == "disable":
        quiesce(live)
    start = time.monotonic()
    monitor = threading.Thread(target=observe)
    monitor.start()
    try:
        host.wxc(cfg, "--dir", cfg["dir"], *DEPLOY[step])
        elapsed = time.monotonic() - start
    finally:
        stopped.set()
        monitor.join()
    return {"wxc_seconds": round(elapsed, 3), "continuity": events}


def outage(url, cid, baseline):
    try:
        command(["docker", "stop", "--time", "20", cid])
        failed = probes.outage(url)
        old_matches(failed, baseline)
    finally:
        start = time.monotonic()
        command(["docker", "start", cid])
        until(lambda: probes.readiness(url), 120)
    return {"failure_probe": failed, "engine_seconds": round(time.monotonic() - start, 3)}


def benchmark(cfg, records, current, live, write):
    mode, url = STEPS[current], cfg["base_url"]
    durations = []
    for _ in range(3):
        start = time.monotonic()
        command(["docker", "restart", live["platform/server"]["id"], live["platform/web"]["id"]], timeout=180)
        until(lambda: probes.available(url, mode), 180)
        elapsed = round(time.monotonic() - start, 3)
        read_state(cfg, records, current, wait=True)
        durations.append(elapsed)
        write({"ready_seconds": elapsed})
    return {"rounds": durations, "median_seconds": median(durations), "http": sample(url, mode, records["baseline"]["http"])}


def batch(cfg, write):
    times = []
    for i in range(33):
        marker = f'{cfg["run_id"]}-batch-{i:02}'
        write({"index": i, "attempt": True})
        pending = probes.create_pending(cfg["base_url"], marker)
        write({"index": i, **pending})
        result = probes.finish_pending(cfg["base_url"], pending["sn"], marker)
        write({"index": i, **result})
        if i >= 3:
            times.append(pending["submit_ms"])
    return {"submit_p95_ms": p95(times), "count": len(times)}


def execute(cfg, records, step, env, mark, write):
    url, path = cfg["base_url"], Path(cfg["dir"])
    if step == "render":
        mark()
        return host.render(cfg, env)
    if step == "preflight":
        return host.preflight(cfg, records)
    if step in RESTORES:
        reference = RESTORES[step][0]
        result = read_state(cfg, records, reference)
        require(result["ledger"] == records[reference]["ledger"], "恢复副本与参考账本不符")
        return {
            "run_id": cfg["run_id"],
            "checkpoint": host.digest(records[reference]),
            "restore_host": cfg["restore_host"],
            "ledger": result["ledger"],
            "http": result["http"],
        }
    if step in ("baseline", "checkpoint"):
        result = read_state(cfg, records, step)
        result["http"] = sample(url, STEPS[step], result["http"])
        return result
    current = [s for s in STEPS if s in records][-1]
    if step == "resume":
        approved = host.lock(cfg, "on", records)
        live = images.verify_running(approved, path, path)
        mark()
        inspect_server(live, "schedules('resume')")
        return read_state(cfg, records, "checkpoint", wait=True)
    if step == "upgrade":
        # 同名 candidate 标签已就位，此时基线只能用旧容器的实际镜像 ID 复核。
        require(host.preflight(cfg, records) == {k: records["preflight"][k] for k in ("off", "on")}, "升级前清单变化")
        old_matches(probes.probe(url, "legacy"), records["baseline"])
        live = records["baseline"]["containers"]
        inspect_server(live, "history()")
    else:
        live = read_state(cfg, records, current)["containers"]
    if step == "soak":
        return soak(url, path, host.lock(cfg, "on", records), live, records["create"]["sn"], records["checkpoint"], write, cfg["soak_seconds"])
    if step in DEPLOY:
        host.lock(cfg, STEPS[step], records, stage=True)
    mark()
    if step.startswith("bench-"):
        return benchmark(cfg, records, current, live, write)
    if step == "batch":
        result = batch(cfg, write)
        read_state(cfg, records, current)
        return result
    if step == "create":
        return probes.create_pending(url, cfg["run_id"], attachment=True)
    if step == "finish":
        outcome = probes.finish_pending(url, records["create"]["sn"], cfg["run_id"])
    elif step == "outage":
        outcome = outage(url, live["platform/flowable"]["id"], records["baseline"])
    else:
        outcome = deploy(cfg, step, live, records["baseline"])
    write(outcome)
    result = read_state(cfg, records, step, wait=True)
    if step == "upgrade":
        result["http"] = sample(url, "off", result["http"])
    return {**result, **outcome}
