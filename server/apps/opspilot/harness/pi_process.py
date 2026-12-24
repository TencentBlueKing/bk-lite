"""One disposable CLI. Only the bundled extension has the other end of the host pipe."""

import asyncio
import json
import os
import secrets
import shutil
import signal
import socket
import tempfile
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from uuid import uuid4

from .types import RunError

PI_ROOT = Path(__file__).resolve().parent.parent / "pi"
CLI = PI_ROOT / "node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
# RPC agent_end includes the history and base64 images, not just the final delta.
FRAME_LIMIT = 64 * 1024 * 1024
OPTIONS = (
    "--mode",
    "rpc",
    "--no-session",
    "--offline",
    "--no-builtin-tools",
    "--no-extensions",
    "--no-mcp",
    "--no-skills",
    "--no-prompt-templates",
    "--no-context-files",
    "--no-themes",
    "--no-approve",
    "--model",
    "opspilot/bound",
    "-e",
    str(PI_ROOT / "extension/index.ts"),
)


async def send(writer, frame):
    raw = json.dumps(frame, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > FRAME_LIMIT:
        raise RunError("智能体消息超过传输上限")
    writer.write(raw + b"\n")
    await writer.drain()


async def read_frame(reader):
    raw = await reader.readline()
    if not raw:
        raise RunError("Pi 进程意外断开")
    frame = json.loads(raw)
    if not isinstance(frame, dict) or not isinstance(frame.get("type"), str):
        raise RunError("Pi 返回了无效事件")
    return frame


@asynccontextmanager
async def _channel(env):
    if os.name != "nt":
        parent, child = socket.socketpair()
        with parent, child:
            env["OPSPILOT_FD"] = str(child.fileno())

            async def connect():
                child.close()
                return await asyncio.open_connection(sock=parent, limit=FRAME_LIMIT)

            yield {"pass_fds": (child.fileno(),), "start_new_session": True}, connect
        return

    loop = asyncio.get_running_loop()
    env["OPSPILOT_PIPE"] = r"\\.\pipe\opspilot-" + uuid4().hex
    env["OPSPILOT_PIPE_KEY"] = secrets.token_hex(32)
    connected = loop.create_future()

    def accept(reader, writer):
        if connected.done():
            writer.close()
        else:
            connected.set_result((reader, writer))

    servers = await loop.start_serving_pipe(
        lambda: asyncio.StreamReaderProtocol(asyncio.StreamReader(limit=FRAME_LIMIT), accept), env["OPSPILOT_PIPE"]
    )
    try:
        yield {}, lambda: connected
    finally:
        for server in servers:
            server.close()


async def _close(process):
    if process.returncode is not None:
        return
    with suppress(BrokenPipeError, ConnectionResetError, TimeoutError):
        await asyncio.wait_for(send(process.stdin, {"type": "abort"}), 0.5)
    process.stdin.close()
    # Drain a pending final RPC record even when the consumer stopped early.
    try:
        await asyncio.wait_for(process.communicate(), 1.5)
    except TimeoutError:
        with suppress(ProcessLookupError):
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
        await process.communicate()


@asynccontextmanager
async def launch():
    node = shutil.which("node")
    if not node or not CLI.is_file():
        raise RunError("未安装 Pi 运行环境，请检查 Node.js 和 OpsPilot 依赖")
    with tempfile.TemporaryDirectory(prefix="opspilot-pi-") as root:
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "LANG") if k in os.environ}
        env.update(HOME=root, USERPROFILE=root, TMPDIR=root, TEMP=root, TMP=root, PI_CODING_AGENT_DIR=root, PATH=str(Path(node).parent))
        async with _channel(env) as (options, connect):
            proc = await asyncio.create_subprocess_exec(
                node,
                str(CLI),
                *OPTIONS,
                cwd=root,
                env=env,
                limit=FRAME_LIMIT,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                **options,
            )
            writer = None
            try:
                async with asyncio.timeout(30):
                    reader, writer = await connect()
                    first = await read_frame(reader)
                    if first["type"] != "init":
                        raise RunError("Pi 扩展启动失败")
                    if os.name == "nt" and not secrets.compare_digest(first["payload"].get("key", ""), env["OPSPILOT_PIPE_KEY"]):
                        raise RunError("Pi 扩展认证失败")
                yield proc, reader, writer, first
            finally:
                if writer is not None:
                    writer.close()
                await _close(proc)


async def configure(proc, run_id):
    for command in ("set_auto_retry", "set_auto_compaction"):
        key = f"{run_id}:{command}"
        await send(proc.stdin, {"id": key, "type": command, "enabled": False})
        while True:
            frame = await read_frame(proc.stdout)
            if frame.get("id") == key:
                if not frame.get("success"):
                    raise RunError("Pi 初始化失败")
                break


async def serve(reader, writer, handle):
    while True:
        frame = await read_frame(reader)
        key = frame["id"]
        async for data in handle(frame["type"], frame["payload"]):
            await send(writer, {"id": key, "data": data})
        await send(writer, {"id": key, "done": True})
