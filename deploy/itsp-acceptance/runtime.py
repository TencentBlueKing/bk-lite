"""宿主机运行检查。仅接收受控字段，Docker、Django 和 WXC 原始输出不写入报告。"""

import json
import math
import os
import re
import signal
import subprocess
import time
from pathlib import Path

import images
import probes

HERE = Path(__file__).resolve().parent


class Blocked(Exception):
    pass


class Discrepancy(Blocked):
    """现场已返回不符合预期的业务证据，禁止以重试覆盖。"""


def require(condition, message):
    if not condition:
        raise Blocked(message)


def command(args, *, source=None, timeout=60):
    env = {key: os.environ[key] for key in ("HOME", "PATH", "DOCKER_CONFIG") if key in os.environ}
    env["DOCKER_CONTEXT"] = "default"
    try:
        with subprocess.Popen(
            args, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True
        ) as proc:
            try:
                output, _ = proc.communicate(source or "", timeout=timeout)
            except BaseException:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                raise
            require(proc.returncode == 0, "子进程失败，请在隔离机核对运行状态")
            return output
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise Blocked("子进程失败或超时，请在隔离机核对运行状态") from None


def inspect_server(containers, expression, *, ledger=False):
    bootstrap = """
import sys, os
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "settings")
from apps.core.celery_runtime import skip_periodic_sync
skip_periodic_sync.set(True)
import django
django.setup()
exec(sys.stdin.read())
"""
    source = (HERE / "scheduler.py").read_text()
    if ledger:
        source += "\n" + (HERE / "ledger.py").read_text()
    source += f"""
import json
try:
    print('ITSP_PROOF=' + json.dumps({expression}))
except Exception as error:
    print('ITSP_BLOCK=' + (str(error) if type(error).__name__ == "LedgerError" or type(error) is RuntimeError else "runtime"))
"""
    cid = containers["platform/server"]["id"]
    output = command(["docker", "exec", "-i", cid, "python3", "-c", bootstrap], source=source)
    proof = [line[11:] for line in output.splitlines() if line.startswith("ITSP_PROOF=")]
    if len(proof) != 1:
        code = re.findall(r"^ITSP_BLOCK=([a-z_]{1,32})$", output, re.M)
        failure = code[0] if code else "runtime"
        if failure not in ("runtime", "incomplete", "inflight", "backlog", "task_notice") and not failure.startswith("receipt_"):
            raise Discrepancy("Server 账本异常 " + failure)
        raise Blocked("Server 核验失败 " + failure)
    return json.loads(proof[0])


def runtime(containers, mode, sn=None, *, action="read"):
    cid = containers["platform/server"]["id"]
    processes = command(["docker", "top", cid, "-eo", "args"])
    require(processes.count("celery -A apps.core.celery beat ") == 1, "平台 Beat 进程数量异常")
    install = mode if sn is None else ("done" if mode == "done" else "pending")
    observed = inspect_server(
        containers,
        f"dict(ledger=probe({install!r}, {sn!r}), jobs=schedules({action!r}), " f"worker=workers({action == 'drain'}), history=history())",
        ledger=True,
    )
    require(len(observed["jobs"]) == (0 if action == "drain" else observed["ledger"]["beat"]), "数据库中实际启用的新版定时任务数不符")
    return observed


def p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def sample(url, mode, baseline=None):
    data = []
    for _ in range(33):
        row = probes.probe(url, mode)
        require(row["legacy_sha256"] == (baseline or row)["legacy_sha256"], "旧单数据已变化")
        baseline = baseline or row
        data.append(row)
    return summarize(data[3:])


def summarize(data):
    timings = {key: p95([r[key] for r in data]) for key in data[0] if key.endswith("_ms")}
    return {"legacy_sha256": data[0]["legacy_sha256"], "p95": timings, "samples": len(data)}


def resources(containers):
    ids = [v["id"] for k, v in containers.items() if k not in images.ONE_SHOT]
    output = command(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemUsage}}", *ids])
    rows = output.splitlines()
    require(len(rows) == len(ids), "容器资源采样不完整")
    cpu, memory = 0.0, 0.0
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    for row in rows:
        match = re.match(r"^([0-9.]+)%\s+([0-9.]+)([KMGT]iB|B)\s*/", row)
        require(match, "容器资源格式未知")
        cpu += float(match[1])
        memory += float(match[2]) * 1024 ** (units.index(match[3]) - 2)
    return {"cpu_percent": round(cpu, 2), "memory_mib": round(memory, 2)}


def soak(url, path, lock, containers, sn, checkpoint, write, duration):
    started = time.monotonic()
    data, since, peak = [], {}, {}
    require(duration >= 1800, "观察时间不得少于 30 分钟")
    while True:
        tick = time.monotonic()
        elapsed = tick - started
        live = images.verify_running(lock, path, path)
        require(live == containers, "观察期间容器重建或重启")
        http = probes.probe(url, "on")
        require(http["legacy_sha256"] == checkpoint["http"]["legacy_sha256"], "观察期间旧单变化")
        load = resources(live)
        for key, value in load.items():
            peak[key] = max(peak.get(key, 0), value)
        status = runtime(live, "on", sn)
        row = {"elapsed": round(elapsed, 2), "http": http, "resources": load, **status}
        write(row)
        require(status["ledger"] == checkpoint["ledger"], "观察期间在途单、附件或回执变化")
        if not data:
            first = status["jobs"]
        for key, depth in status["worker"]["ready"].items():
            if depth == 0:
                since.pop(key, None)
            require(not depth or elapsed - since.setdefault(key, elapsed) < 300, "同一队列连续采样积压超过 300 秒")
        data.append(http)
        require(time.monotonic() - tick <= 60, "观察采样超时")
        if elapsed >= duration:
            break
        time.sleep(max(0, tick + 60 - time.monotonic()))
    require(all(status["jobs"].get(name, 0) > count for name, count in first.items()), "定时任务计数未全部增长")
    return {"duration": round(elapsed, 2), "peak": peak, "http": summarize(data)}
