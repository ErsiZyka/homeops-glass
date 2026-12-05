"""WebSocket interactive terminal service (real Linux PTY or Windows/Demo shell)."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import signal
import struct
from pathlib import Path
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from app.config import get_settings
from app.services.system_monitor import is_demo_mode

if os.name == "posix":
    import fcntl
    import pty
    import termios


def _set_pty_size(fd: int, rows: int, cols: int) -> None:
    if os.name != "posix":
        return
    try:
        winsize = struct.pack("HHHH", max(10, rows), max(20, cols), 0, 0)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)
    except OSError:
        pass


async def _run_posix_pty(websocket: WebSocket) -> None:
    settings = get_settings()
    shell = settings.terminal_shell if Path(settings.terminal_shell).exists() else "/bin/bash"
    if not Path(shell).exists():
        shell = "/bin/sh"

    cwd = settings.projects_dir if Path(settings.projects_dir).exists() else str(Path.home())
    pid, master_fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        env = os.environ.copy()
        env.setdefault("TERM", "xterm-256color")
        os.execvpe(shell, [shell, "-l"], env)

    _set_pty_size(master_fd, 28, 100)
    loop = asyncio.get_running_loop()

    async def pty_to_ws() -> None:
        try:
            while True:
                data = await loop.run_in_executor(None, os.read, master_fd, 4096)
                if not data:
                    break
                await websocket.send_text(data.decode("utf-8", errors="replace"))
        except OSError:
            pass

    reader_task = asyncio.create_task(pty_to_ws())
    try:
        while True:
            msg = await websocket.receive_text()
            if msg.startswith("{"):
                try:
                    parsed: dict[str, Any] = json.loads(msg)
                    if parsed.get("type") == "resize":
                        _set_pty_size(master_fd, int(parsed.get("rows", 28)), int(parsed.get("cols", 100)))
                        continue
                except (ValueError, TypeError):
                    pass
            os.write(master_fd, msg.encode("utf-8", errors="ignore"))
    except WebSocketDisconnect:
        pass
    finally:
        reader_task.cancel()
        try:
            os.close(master_fd)
        except OSError:
            pass
        try:
            os.kill(pid, signal.SIGTERM)
            os.waitpid(pid, os.WNOHANG)
        except OSError:
            pass


def _eval_demo_command(cmd: str) -> str:
    clean = cmd.strip()
    if not clean:
        return ""
    parts = shlex.split(clean) if clean else []
    head = parts[0] if parts else ""

    if head == "help":
        return (
            "Comandi disponibili (Preview Shell):\r\n"
            "  ls [dir]      Mostra file o /srv/projects\r\n"
            "  docker ps     Mostra container attivi su MI9\r\n"
            "  free -h       Memoria 16 GB condivisa\r\n"
            "  df -h         Spazio SSD 256 GB\r\n"
            "  ollama list   Modelli AI locali\r\n"
            "  neofetch      Riepilogo sistema MI9\r\n"
            "  clear         Pulisce lo schermo\r\n"
        )
    if head == "pwd":
        return "/srv/projects\r\n"
    if head == "whoami":
        return "mi9\r\n"
    if head == "uname":
        return "Linux mi9-ubuntu 6.8.0-49-generic #49-Ubuntu SMP PREEMPT_DYNAMIC x86_64 GNU/Linux\r\n"
    if head == "ls":
        return "backup-nightly/  mi9.project.example.json  portfolio-web/  tg-bot-ai/  tg-bot-server/\r\n"
    if clean.startswith("docker ps"):
        return (
            "CONTAINER ID   IMAGE                               STATUS                  NAMES\r\n"
            "c01a77f901a1   ghcr.io/coollabsio/coolify:latest   Up 14 days (healthy)    coolify\r\n"
            "c01a77f902b2   traefik:v3.1                        Up 14 days (healthy)    coolify-proxy\r\n"
            "pg16998a31c3   postgres:16-alpine                  Up 14 days (healthy)    postgres-main\r\n"
            "ol94001c53e5   ollama/ollama:rocm                  Up 6 days               ollama\r\n"
            "tg11022d64f6   mi9/tg-bot-server:1.2               Up 9 days               tg-bot-server\r\n"
        )
    if clean.startswith("free"):
        return (
            "               total        used        free      shared  buff/cache   available\r\n"
            "Mem:            15Gi       7.4Gi       2.9Gi       680Mi       5.1Gi       7.9Gi\r\n"
            "Swap:          4.0Gi          0B       4.0Gi\r\n"
        )
    if clean.startswith("df"):
        return (
            "Filesystem      Size  Used Avail Use% Mounted on\r\n"
            "/dev/nvme0n1p2  256G  118G  138G  46% /\r\n"
        )
    if clean.startswith("ollama list"):
        return (
            "NAME                       ID              SIZE      MODIFIED\r\n"
            "qwen2.5:3b-instruct        357c53fb659c    2.0 GB    2 days ago\r\n"
            "llama3.2:3b                a80c4f17acd5    2.0 GB    4 days ago\r\n"
            "qwen2.5-coder:7b           2b0496514337    4.7 GB    1 week ago\r\n"
        )
    if head == "neofetch":
        return (
            "  MI9@ubuntu\r\n"
            "  ----------\r\n"
            "  Host: MI9 Mini PC\r\n"
            "  OS: Ubuntu Server 24.04.1 LTS x86_64\r\n"
            "  CPU: AMD Ryzen 5 7640HS (12) @ 5.000GHz\r\n"
            "  GPU: AMD Radeon 760M (RDNA 3, 8 CU)\r\n"
            "  Memory: 7420MiB / 16000MiB\r\n"
        )
    if head == "clear":
        return "\x1b[2J\x1b[H"
    return f"bash: {head}: comando simulato (digita 'help' o collega su Ubuntu Server per shell PTY reale)\r\n"


async def _run_demo_shell(websocket: WebSocket) -> None:
    prompt = "\x1b[32mmi9@ubuntu\x1b[0m:\x1b[34m/srv/projects\x1b[0m$ "
    await websocket.send_text(
        "\x1b[1;36mMI9 Control Web Terminal (Preview Mode su Windows)\x1b[0m\r\n"
        "Su Ubuntu Server questo terminale apre una sessione bash PTY reale.\r\n"
        "Digita \x1b[33mhelp\x1b[0m per i comandi rapidi.\r\n\r\n" + prompt
    )
    buf = ""
    try:
        while True:
            msg = await websocket.receive_text()
            if msg.startswith("{"):
                try:
                    parsed = json.loads(msg)
                    if parsed.get("type") == "resize":
                        continue
                except ValueError:
                    pass
            for ch in msg:
                if ch in ("\r", "\n"):
                    await websocket.send_text("\r\n")
                    out = _eval_demo_command(buf)
                    buf = ""
                    if out:
                        await websocket.send_text(out)
                    await websocket.send_text(prompt)
                elif ch in ("\x7f", "\b"):
                    if buf:
                        buf = buf[:-1]
                        await websocket.send_text("\b \b")
                elif ch == "\x03":
                    buf = ""
                    await websocket.send_text("^C\r\n" + prompt)
                elif ord(ch) >= 32:
                    buf += ch
                    await websocket.send_text(ch)
    except WebSocketDisconnect:
        pass


async def handle_terminal_ws(websocket: WebSocket) -> None:
    settings = get_settings()
    if not settings.terminal_enabled:
        await websocket.send_text("\r\n[ERR] Terminale web disabilitato in .env (TERMINAL_ENABLED=false)\r\n")
        await websocket.close(code=1008)
        return

    if os.name == "posix" and not is_demo_mode():
        await _run_posix_pty(websocket)
    else:
        await _run_demo_shell(websocket)
