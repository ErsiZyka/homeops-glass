"""Multi-session WebSocket terminal service (asyncssh host PTY, safe non-blocking Linux PTY, or demo shell)."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import signal
import subprocess
from pathlib import Path
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from app.config import get_settings
from app.db import db
from app.security import redact_secrets
from app.services.ssh_service import connect_ssh_for_kwargs, resolve_ssh_connection_kwargs
from app.services.system_monitor import is_demo_mode

if os.name == "posix":
    import fcntl
    import pty
    import termios

_TERMINAL_SEMAPHORE = asyncio.Semaphore(10)


def _set_pty_size(fd: int, rows: int, cols: int) -> None:
    if os.name != "posix":
        return
    try:
        import struct

        winsize = struct.pack("HHHH", max(10, rows), max(20, cols), 0, 0)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)
    except OSError:
        pass


async def _run_asyncssh_pty(websocket: WebSocket, ssh_kwargs: dict[str, Any]) -> None:
    async with await connect_ssh_for_kwargs(ssh_kwargs) as conn:
        process = await conn.create_process(
            term_type="xterm-256color",
            term_size=(100, 28),
            encoding="utf-8",
            errors="replace",
        )

        async def ssh_to_ws() -> None:
            try:
                while True:
                    chunk = await process.stdout.read(4096)
                    if not chunk:
                        break
                    await websocket.send_text(chunk)
            except Exception:
                pass

        async def err_to_ws() -> None:
            try:
                while True:
                    chunk = await process.stderr.read(4096)
                    if not chunk:
                        break
                    await websocket.send_text(chunk)
            except Exception:
                pass

        t1 = asyncio.create_task(ssh_to_ws())
        t2 = asyncio.create_task(err_to_ws())
        try:
            while True:
                msg = await websocket.receive_text()
                if msg.startswith("{"):
                    try:
                        parsed: dict[str, Any] = json.loads(msg)
                        if parsed.get("type") == "resize":
                            cols = max(20, int(parsed.get("cols", 100)))
                            rows = max(10, int(parsed.get("rows", 28)))
                            process.change_terminal_size(cols, rows)
                            continue
                    except (ValueError, TypeError):
                        pass
                process.stdin.write(msg)
        except WebSocketDisconnect:
            pass
        finally:
            t1.cancel()
            t2.cancel()
            process.terminate()


async def _run_safe_local_pty(websocket: WebSocket) -> None:
    """Non-blocking POSIX PTY using loop.add_reader + sanitized env (no secret inheritance)."""
    settings = get_settings()
    shell = settings.terminal_shell if Path(settings.terminal_shell).exists() else "/bin/bash"
    if not Path(shell).exists():
        shell = "/bin/sh"
    cwd = settings.projects_dir if Path(settings.projects_dir).exists() else str(Path.home())

    master_fd, slave_fd = pty.openpty()
    _set_pty_size(master_fd, 28, 100)
    os.set_blocking(master_fd, False)
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": cwd,
        "TERM": "xterm-256color",
        "LANG": "C.UTF-8",
    }

    proc: subprocess.Popen[bytes] | None = None
    loop = asyncio.get_running_loop()
    out_queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    def _on_pty_read() -> None:
        try:
            data = os.read(master_fd, 4096)
            if data:
                out_queue.put_nowait(data)
            else:
                out_queue.put_nowait(None)
        except BlockingIOError:
            return
        except OSError:
            out_queue.put_nowait(None)

    try:
        proc = subprocess.Popen(
            [shell, "-l"],
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            cwd=cwd,
            env=env,
            start_new_session=True,
            close_fds=True,
        )
    finally:
        try:
            os.close(slave_fd)
        except OSError:
            pass

    if proc is None:
        os.close(master_fd)
        return

    loop.add_reader(master_fd, _on_pty_read)

    async def pty_to_ws() -> None:
        try:
            while True:
                data = await out_queue.get()
                if data is None:
                    break
                await websocket.send_text(data.decode("utf-8", errors="replace"))
        except Exception:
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
            loop.remove_reader(master_fd)
        except Exception:
            pass
        try:
            os.close(master_fd)
        except OSError:
            pass
        if proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except OSError:
                proc.terminate()
            try:
                await asyncio.to_thread(proc.wait, 2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except OSError:
                    proc.kill()
                await asyncio.to_thread(proc.wait, 2)


def _eval_demo_command(cmd: str) -> str:
    clean = cmd.strip()
    if not clean:
        return ""
    parts = shlex.split(clean) if clean else []
    head = parts[0] if parts else ""
    if head == "help":
        return (
            "Comandi disponibili (Preview Shell):\r\n"
            "  ls [dir]      Mostra /srv/projects\r\n"
            "  docker ps     Container su MI9\r\n"
            "  free -h       RAM 16 GB condivisa\r\n"
            "  df -h         Spazio SSD 256 GB\r\n"
            "  ollama list   Modelli AI locali\r\n"
            "  neofetch      Riepilogo MI9\r\n"
            "  clear         Pulisce schermo\r\n"
        )
    if head == "pwd":
        return "/srv/projects\r\n"
    if head == "whoami":
        return "mi9\r\n"
    if head == "uname":
        return "Linux mi9-ubuntu 6.8.0-49-generic #49-Ubuntu SMP x86_64 GNU/Linux\r\n"
    if head == "ls":
        return "backup-nightly/  mi9.project.example.json  portfolio-web/  tg-bot-ai/  tg-bot-server/\r\n"
    if clean.startswith("docker ps"):
        return (
            "CONTAINER ID   IMAGE                               STATUS                  NAMES\r\n"
            "c01a77f901a1   ghcr.io/coollabsio/coolify:latest   Up 14 days (healthy)    coolify\r\n"
            "pg16998a31c3   postgres:16-alpine                  Up 14 days (healthy)    postgres-main\r\n"
            "ol94001c53e5   ollama/ollama:rocm                  Up 6 days               ollama\r\n"
        )
    if clean.startswith("free"):
        return "Mem: 15Gi total, 7.4Gi used, 7.9Gi available\r\n"
    if clean.startswith("df"):
        return "/dev/nvme0n1p2  256G  118G  138G  46% /\r\n"
    if clean.startswith("ollama list"):
        return "qwen2.5:3b-instruct  2.0 GB\r\nllama3.2:3b  2.0 GB\r\nqwen2.5-coder:7b  4.7 GB\r\n"
    if head == "neofetch":
        return "MI9@ubuntu · AMD Ryzen 5 7640HS (12) · Radeon 760M · 16 GB RAM\r\n"
    if head == "clear":
        return "\x1b[2J\x1b[H"
    return f"bash: {head}: comando preview (collega profilo SSH per shell reale sull'host Ubuntu)\r\n"


async def _run_demo_shell(websocket: WebSocket, session_label: str) -> None:
    prompt = "\x1b[32mmi9@ubuntu\x1b[0m:\x1b[34m/srv/projects\x1b[0m$ "
    await websocket.send_text(
        f"\x1b[1;36mMI9 Control Web Terminal ({session_label})\x1b[0m\r\n"
        "Configura un profilo SSH reale in 'Terminale SSH' per collegarti all'host Ubuntu.\r\n"
        "Digita \x1b[33mhelp\x1b[0m per i comandi preview.\r\n\r\n" + prompt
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


async def handle_terminal_ws(websocket: WebSocket, username: str, profile_id: str | None) -> None:
    settings = get_settings()
    if not settings.terminal_enabled:
        await websocket.send_text("\r\n[ERR] Terminale web disabilitato (TERMINAL_ENABLED=false)\r\n")
        await websocket.close(code=1008)
        return

    if _TERMINAL_SEMAPHORE.locked():
        # Attempt quick acquire
        try:
            await asyncio.wait_for(_TERMINAL_SEMAPHORE.acquire(), timeout=0.5)
        except asyncio.TimeoutError:
            await websocket.send_text("\r\n[ERR] Troppe sessioni terminali contemporanee aperte.\r\n")
            await websocket.close(code=1013)
            return
    else:
        await _TERMINAL_SEMAPHORE.acquire()

    client_ip = websocket.client.host if websocket.client else ""
    try:
        try:
            ssh_kwargs = resolve_ssh_connection_kwargs(profile_id)
        except Exception as exc:
            await websocket.send_text(f"\r\n\x1b[31m[SSH CONFIG ERRORE] {redact_secrets(str(exc))}\x1b[0m\r\n")
            await websocket.close(code=1011)
            return

        db.record_audit(
            username,
            "admin",
            "terminal_connect",
            profile_id or "local",
            "ok",
            client_ip,
            {"ssh": bool(ssh_kwargs)},
        )

        try:
            if ssh_kwargs is not None:
                try:
                    await _run_asyncssh_pty(websocket, ssh_kwargs)
                except Exception as exc:
                    await websocket.send_text(
                        f"\r\n\x1b[31m[SSH ERRORE] {redact_secrets(str(exc))}\x1b[0m\r\n"
                    )
                    await websocket.close(code=1011)
            elif os.name == "posix" and not is_demo_mode():
                await _run_safe_local_pty(websocket)
            else:
                await _run_demo_shell(websocket, profile_id or "Preview")
        finally:
            db.record_audit(username, "admin", "terminal_disconnect", profile_id or "local", "ok", client_ip)
    finally:
        _TERMINAL_SEMAPHORE.release()
