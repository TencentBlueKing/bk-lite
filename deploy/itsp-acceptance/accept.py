"""隔离 Linux 单机双开验收。默认只展示步骤，不执行部署。"""

import argparse
import fcntl
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import host
import probes
from runtime import Blocked, require
from workflow import DEPLOY, EXTRA, RESTORES, SNAPSHOTS, STEPS, WRITES, execute, read_state


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(path, obj):
    temp = path.with_suffix(".tmp")
    with temp.open("w") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def valid_restore(records, cfg, name, proof, snapshot):
    reference = RESTORES[name][0]
    return (
        reference in records
        and proof
        and proof.get("run_id") == cfg["run_id"]
        and proof.get("restore_host") == cfg["restore_host"]
        and proof.get("snapshot") == snapshot
        and proof.get("checkpoint") == host.digest(records[reference])
        and proof.get("ledger") == records[reference]["ledger"]
        and proof.get("http", {}).get("legacy_sha256") == records["baseline"]["http"]["legacy_sha256"]
    )


def check_step(args, cfg, state):
    records, step = state["records"], args.step
    completed = [s for s in STEPS if s in records]
    require(completed == list(STEPS)[: len(completed)], "已有记录缺步")
    require(step not in records, "本步骤已经完成，拒绝重复执行")
    if step in WRITES:
        require(args.apply == cfg["run_id"], "写操作需显式传 --apply 及本轮 run_id")
    if step in SNAPSHOTS:
        require(re.fullmatch(r"[a-zA-Z0-9._-]{4,80}", args.snapshot or ""), "需要已核实的离线恢复点编号 --snapshot")
        if step == "disable":
            require(args.snapshot != records.get("upgrade", {}).get("snapshot"), "需要新的停写恢复点")
        name = next(name for name, (_, target) in RESTORES.items() if target == step)
        path = Path(cfg["work"]) / cfg["run_id"] / f"{name}.json"
        require(path.is_file() and valid_restore(records, cfg, name, json.loads(path.read_text()), args.snapshot), "缺少与本轮快照匹配的独立恢复证据 " + name)
    if step == "resume":
        require(state.get("inflight") == "disable", "仅可在关停中断时恢复托管调度")
        return
    require(not state.get("inflight"), "上次写操作未确认，请保留现场并核查，禁止重放")
    if step in RESTORES:
        reference, before = RESTORES[step]
        require(reference in records and before not in records, "需在对应停写点的独立恢复副本执行")
        require(args.snapshot and re.fullmatch(r"[a-zA-Z0-9._-]{4,80}", args.snapshot), "请指定实际恢复点编号")
    elif step in EXTRA:
        require(completed and completed[-1] == EXTRA[step], "不在本项测量窗口")
    else:
        require(len(completed) < len(STEPS) and step == list(STEPS)[len(completed)], "执行顺序错误，请查看 report")
    if step in ("create", "batch"):
        require(os.getenv("ITSP_WORKFLOW_KEY") == "itsm_request", "仅使用受控 itsm_request 流程")


def evaluate(records, restored, cfg):
    missing = [s for s in (*STEPS, *EXTRA) if s not in records]
    failed = []
    for step, (_, before) in RESTORES.items():
        if not records.get(before, {}).get("snapshot") or not valid_restore(records, cfg, step, restored.get(step), records[before]["snapshot"]):
            missing.append(step)
    for step in DEPLOY.keys() & records.keys():
        continuity = records[step].get("continuity")
        if not continuity or not all(row["ok"] for row in continuity):
            failed.append(step + " 部署期间旧链路存在中断或缺少样本")
    if "baseline" in records:
        limit = records["baseline"]["http"]["p95"]["legacy_ms"] * 1.2
        for step in ("upgrade", "checkpoint", "soak", *[s for s in EXTRA if s.startswith("bench-")]):
            if step in records:
                times = records[step]["http"]["p95"]
                if times["legacy_ms"] > limit:
                    failed.append(step + " 旧单 p95 增幅超过 20%")
                if times.get("ticket_ms", 0) > 2000:
                    failed.append(step + " 新列表 p95 超过 2 秒")
    if "bench-legacy" in records and "bench-off" in records:
        if records["bench-off"]["median_seconds"] > 1.2 * records["bench-legacy"]["median_seconds"]:
            failed.append("关闭态应用重启中位数增幅超过 20%")
    for step, key, limit in (("outage", "engine_seconds", 120), ("create", "request_ms", 180000), ("batch", "submit_p95_ms", 5000)):
        if step in records and records[step][key] > limit:
            failed.append(step + " 超过 " + key + " 预算")
    return missing, failed


def report(cfg, state, root):
    evidence = {key: json.loads((root / f"{key}.json").read_text()) for key in RESTORES if (root / f"{key}.json").exists()}
    missing, failed = evaluate(state["records"], evidence, cfg)
    if state.get("inflight"):
        failed.append("写操作结果未知 " + state["inflight"])
    metrics = {}
    for step, result in state["records"].items():
        values = {
            k: result[k]
            for k in ("median_seconds", "engine_seconds", "wxc_seconds", "duration", "peak", "submit_p95_ms", "request_ms", "submit_ms", "count")
            if k in result
        }
        if "p95" in result.get("http", {}):
            values["p95"] = result["http"]["p95"]
        if "continuity" in result:
            samples = result["continuity"]
            values["legacy_samples"] = len(samples)
            values["entry_errors"] = sum(not item["entry"] for item in samples)
            values["gateway_errors"] = sum(not item["gateway"] for item in samples)
        if values:
            metrics[step] = values
    summary = {
        "run_id": cfg["run_id"],
        "completed": list(state["records"]),
        "missing": missing,
        "metrics": metrics,
        "failed": failed,
        "automatic": "BLOCKED" if missing or failed else "PASS",
        "manual": "仍需现场验收旧版 SSO 与回调、历史数据、外发与作业、全仓回归及发布审批",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 2 if missing or failed else 0


def run(args):
    if args.step == "plan":
        for name in STEPS:
            for step in (name, *(key for key, parent in EXTRA.items() if parent == name)):
                print(f"{step:16} {STEPS[name]:7} " + ("需 --apply" if step in WRITES else "只读核验"))
        print("restore-legacy 和 restore 在独立恢复机执行。report 仅评估自动项。")
        return 0
    cfg = host.config(args.config)
    root = Path(cfg["work"]) / cfg["run_id"]
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(root.resolve() == root and root.stat().st_uid == os.geteuid() and not root.stat().st_mode & 0o077, "轮次目录须归当前用户独占，权限 0700")
    with (root / ".lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        file = root / "state.json"
        state = json.loads(file.read_text()) if file.exists() else {"config": host.digest(cfg), "records": {}}
        require(state["config"] == host.digest(cfg), "同一轮不可更换配置")
        if args.step == "report":
            return report(cfg, state, root)
        records = state["records"]
        env = host.check_host(cfg, clone=args.step in RESTORES, opened="enable" in records)
        if args.step == "inspect":
            require(args.stage in STEPS, "请用 --stage 指定要核查的目标步骤")
            read_state(cfg, records, args.stage)
            print("当前状态符合目标步骤，未补记验收结果")
            return 0
        check_step(args, cfg, state)

        def mark():
            if args.step != "resume":
                state["inflight"] = args.step
                save(file, state)

        def write(data):
            with (root / "events.jsonl").open("a") as stream:
                event = {"step": args.step, "at": stamp(), **data}
                stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")

        write({"event": "start"})
        try:
            result = execute(cfg, records, args.step, env, mark, write)
        except BaseException:
            write({"event": "blocked"})
            raise
        result["at"] = stamp()
        if args.step in SNAPSHOTS or args.step in RESTORES:
            result["snapshot"] = args.snapshot
        if args.step in RESTORES:
            save(root / f"{args.step}.json", result)
        elif args.step != "resume":
            records[args.step] = result
            state.pop("inflight", None)
            save(file, state)
        write({"event": "complete"})
        print(args.step + " 核验完成" + ("，原轮次仍冻结" if args.step == "resume" else ""))
        return 0


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", nargs="?", default="plan", choices=["plan", *STEPS, *EXTRA, *RESTORES, "report", "inspect", "resume"])
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--apply", metavar="RUN_ID", help="明确授权本步写操作，仅限隔离演练")
    parser.add_argument("--snapshot", help="已核准的恢复点编号，禁止填写地址或凭据")
    parser.add_argument("--stage", choices=STEPS, help="inspect 只核查当前状态，不修改验收结论")
    args = parser.parse_args()
    try:
        return run(args)
    except (Blocked, probes.ProbeError) as error:
        print("阻断", args.step, str(error), file=sys.stderr)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
        print("阻断", args.step, type(error).__name__, "请核对目录、配置、镜像及容器", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
