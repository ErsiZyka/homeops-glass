"""Real external MCP client E2E tests over stdio protocol across 5 distinct application stacks."""

from __future__ import annotations

import http.server
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
MCP_SCRIPT = REPO_ROOT / "mcp_server" / "mi9_mcp_server.py"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.security import hash_password  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _extract_tool_json(result: Any) -> dict[str, Any]:
    err = getattr(result, "is_error", getattr(result, "isError", False))
    assert not err, f"MCP tool returned error: {result.content}"
    texts = [getattr(c, "text", "") for c in result.content if hasattr(c, "text")]
    joined = "\n".join(texts).strip()
    assert joined, "Empty MCP tool response"
    return json.loads(joined)


class _MockTelegramHandler(http.server.BaseHTTPRequestHandler):
    received_paths: list[str] = []

    def do_GET(self) -> None:  # noqa: N802
        self.__class__.received_paths.append(self.path)
        body = json.dumps({"ok": True, "result": []}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        return


def _wait_for_http(url: str, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=1.0)
            if r.status_code < 500:
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Server did not become ready at {url}")


def _postgres_reachable(pg_url: str) -> bool:
    try:
        from urllib.parse import urlparse

        parsed = urlparse(pg_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 5432
        with socket.create_connection((host, port), timeout=1.5):
            return True
    except OSError:
        return False


@pytest.fixture()
def live_mi9_server(tmp_path: Path):
    """Launch an isolated live Uvicorn server with DEMO_MODE=false and return (base_url, agent_token)."""
    port = _free_port()
    data_dir = tmp_path / "data"
    proj_dir = tmp_path / "projects"
    data_dir.mkdir(parents=True, exist_ok=True)
    proj_dir.mkdir(parents=True, exist_ok=True)

    admin_pwd = "mi9-e2e-strong-admin-pwd"
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(BACKEND_DIR),
            "DEMO_MODE": "false",
            "MI9_HOST": "127.0.0.1",
            "MI9_PORT": str(port),
            "DATA_DIR": str(data_dir),
            "PROJECTS_DIR": str(proj_dir),
            "ALLOWED_FILE_ROOTS": str(proj_dir),
            "SECRET_KEY": "mcp-e2e-isolated-secret-key-at-least-32-chars",
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "",
            "ADMIN_PASSWORD_HASH": hash_password(admin_pwd),
            "ENABLE_BOOTSTRAP_AGENT_KEY": "false",
        }
    )

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        _wait_for_http(f"{base_url}/api/health", timeout=20.0)
        with httpx.Client(base_url=base_url, timeout=10.0) as client:
            login_resp = client.post(
                "/api/auth/login",
                json={"username": "admin", "password": admin_pwd},
            )
            assert login_resp.status_code == 200, login_resp.text
            csrf = login_resp.json()["csrf_token"]
            tok_resp = client.post(
                "/api/security/tokens",
                headers={"X-MI9-CSRF": csrf},
                json={
                    "name": "external-coding-agent-e2e",
                    "scopes": [
                        "server:read",
                        "files:write",
                        "env:write",
                        "projects:read",
                        "projects:deploy",
                        "projects:rollback",
                        "logs:read",
                        "alerts:read",
                    ],
                },
            )
            assert tok_resp.status_code == 200, tok_resp.text
            token = tok_resp.json()["token"]
        yield base_url, token, proj_dir, admin_pwd
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.mark.anyio
async def test_external_mcp_agent_5_stacks_end_to_end(live_mi9_server, tmp_path: Path) -> None:
    """Simulate a real external coding agent deploying 5 distinct stacks via MCP stdio protocol."""
    base_url, agent_token, _, admin_pwd = live_mi9_server

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(MCP_SCRIPT), "--transport", "stdio"],
        env={
            **os.environ,
            "MI9_URL": base_url,
            "MI9_API_KEY": agent_token,
        },
    )

    deployed_slugs: list[str] = []

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # Discover tools via MCP protocol
            tools_res = await session.list_tools()
            tool_names = {t.name for t in tools_res.tools}
            assert {
                "mi9_get_server_profile",
                "mi9_analyze_local_project",
                "mi9_upload_project",
                "mi9_set_project_env",
                "mi9_deploy_project",
                "mi9_get_project_status",
                "mi9_get_project_logs",
                "mi9_list_projects",
                "mi9_rollback_project",
                "mi9_list_alerts",
            }.issubset(tool_names)

            # Step 1: Agent inspects unknown server profile via MCP
            prof = _extract_tool_json(await session.call_tool("mi9_get_server_profile", {}))
            assert prof["mode"] == "live"
            assert prof["resources"]["ram_total_gb"] > 0
            occupied = set(prof["occupied_ports"])

            def pick_port() -> int:
                while True:
                    p = _free_port()
                    if p not in occupied and p not in {8000, 8088, 11434} and p >= 1024:
                        occupied.add(p)
                        return p

            try:
                # ================================================================
                # STACK 1: Python Telegram Bot (real HTTP polling + encrypted env)
                # ================================================================
                _MockTelegramHandler.received_paths = []
                tg_srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _MockTelegramHandler)
                tg_port = tg_srv.server_address[1]
                tg_thread = threading.Thread(target=tg_srv.serve_forever, daemon=True)
                tg_thread.start()
                try:
                    tg_src = tmp_path / "tg-bot-src"
                    tg_src.mkdir()
                    (tg_src / "requirements.txt").write_text("# stdlib polling bot\n", encoding="utf-8")
                    (tg_src / "bot.py").write_text(
                        "import os, time, urllib.request\n"
                        "ver = 'TG_BOT_V1'\n"
                        "token = os.environ['TELEGRAM_BOT_TOKEN']\n"
                        "api = os.environ['TELEGRAM_API_BASE'].rstrip('/')\n"
                        "print(f'BOOT {ver} token_len={len(token)}', flush=True)\n"
                        "while True:\n"
                        "    try:\n"
                        "        with urllib.request.urlopen(f'{api}/bot{token}/getUpdates', timeout=2) as r:\n"
                        "            print(f'{ver}_POLL HTTP={r.status}', flush=True)\n"
                        "    except Exception as exc:\n"
                        "        print(f'{ver}_ERR {exc}', flush=True)\n"
                        "    time.sleep(0.5)\n",
                        encoding="utf-8",
                    )

                    an_tg = _extract_tool_json(
                        await session.call_tool("mi9_analyze_local_project", {"local_path": str(tg_src)})
                    )
                    assert an_tg["recommended_runtime"] == "script"

                    _extract_tool_json(
                        await session.call_tool(
                            "mi9_upload_project",
                            {"slug": "mcp-tg-bot", "local_path": str(tg_src), "version": "v1"},
                        )
                    )
                    _extract_tool_json(
                        await session.call_tool(
                            "mi9_set_project_env",
                            {
                                "slug": "mcp-tg-bot",
                                "env_json": json.dumps(
                                    {
                                        "TELEGRAM_BOT_TOKEN": "999000:super-secret-tg-token",
                                        "TELEGRAM_API_BASE": f"http://127.0.0.1:{tg_port}",
                                    }
                                ),
                            },
                        )
                    )
                    dep_tg1 = _extract_tool_json(
                        await session.call_tool(
                            "mi9_deploy_project",
                            {
                                "slug": "mcp-tg-bot",
                                "name": "MCP Telegram Bot",
                                "project_type": "telegram_bot",
                                "runtime": "script",
                                "version": "v1",
                                "mem_mb": 256,
                            },
                        )
                    )
                    deployed_slugs.append("mcp-tg-bot")
                    assert dep_tg1["project"]["status"] == "running"

                    deadline = time.time() + 5.0
                    while time.time() < deadline and not _MockTelegramHandler.received_paths:
                        time.sleep(0.2)
                    assert any("/getUpdates" in p for p in _MockTelegramHandler.received_paths)

                    logs_tg1 = _extract_tool_json(
                        await session.call_tool("mi9_get_project_logs", {"slug": "mcp-tg-bot"})
                    )
                    joined_tg1 = "\n".join(logs_tg1["lines"])
                    assert "TG_BOT_V1" in joined_tg1
                    assert "999000:super-secret-tg-token" not in joined_tg1

                    # Update to v2, then rollback to v1
                    (tg_src / "bot.py").write_text(
                        (tg_src / "bot.py").read_text(encoding="utf-8").replace("TG_BOT_V1", "TG_BOT_V2"),
                        encoding="utf-8",
                    )
                    _extract_tool_json(
                        await session.call_tool(
                            "mi9_upload_project",
                            {"slug": "mcp-tg-bot", "local_path": str(tg_src), "version": "v2"},
                        )
                    )
                    dep_tg2 = _extract_tool_json(
                        await session.call_tool(
                            "mi9_deploy_project",
                            {
                                "slug": "mcp-tg-bot",
                                "name": "MCP Telegram Bot",
                                "project_type": "telegram_bot",
                                "runtime": "script",
                                "version": "v2",
                                "mem_mb": 256,
                            },
                        )
                    )
                    assert dep_tg2["project"]["version"] == "v2"
                    rb_tg = _extract_tool_json(
                        await session.call_tool("mi9_rollback_project", {"slug": "mcp-tg-bot", "version": "v1"})
                    )
                    assert rb_tg["project"]["version"] == "v1"
                    assert rb_tg["project"]["status"] == "running"
                finally:
                    tg_srv.shutdown()
                    tg_srv.server_close()

                # ================================================================
                # STACK 2: FastAPI API (v1 -> v2 -> rollback v1 -> broken v3 auto-rollback)
                # ================================================================
                fa_port = pick_port()
                fa_src = tmp_path / "fastapi-src"
                fa_src.mkdir()
                (fa_src / "requirements.txt").write_text("fastapi\nuvicorn\n", encoding="utf-8")
                (fa_src / "main.py").write_text(
                    "import os\n"
                    "from fastapi import FastAPI\n"
                    "app = FastAPI()\n"
                    "@app.get('/health')\n"
                    "def health():\n"
                    "    return {'ok': True, 'version': 'v1', 'secret_len': len(os.environ.get('API_KEY', ''))}\n",
                    encoding="utf-8",
                )

                _extract_tool_json(
                    await session.call_tool(
                        "mi9_upload_project",
                        {"slug": "mcp-fastapi", "local_path": str(fa_src), "version": "v1"},
                    )
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_set_project_env",
                        {"slug": "mcp-fastapi", "env_json": json.dumps({"API_KEY": "secret-api-99"})},
                    )
                )
                dep_fa1 = _extract_tool_json(
                    await session.call_tool(
                        "mi9_deploy_project",
                        {
                            "slug": "mcp-fastapi",
                            "name": "MCP FastAPI Service",
                            "project_type": "api",
                            "runtime": "script",
                            "version": "v1",
                            "ports": [f"{fa_port}:{fa_port}"],
                            "health_url": f"http://127.0.0.1:{fa_port}/health",
                            "mem_mb": 512,
                        },
                    )
                )
                deployed_slugs.append("mcp-fastapi")
                assert dep_fa1["project"]["status"] == "running"
                r_fa1 = httpx.get(f"http://127.0.0.1:{fa_port}/health", timeout=3.0)
                assert r_fa1.status_code == 200
                assert r_fa1.json()["version"] == "v1"

                # v2
                (fa_src / "main.py").write_text(
                    (fa_src / "main.py").read_text(encoding="utf-8").replace("'v1'", "'v2'"),
                    encoding="utf-8",
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_upload_project",
                        {"slug": "mcp-fastapi", "local_path": str(fa_src), "version": "v2"},
                    )
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_deploy_project",
                        {
                            "slug": "mcp-fastapi",
                            "name": "MCP FastAPI Service",
                            "project_type": "api",
                            "runtime": "script",
                            "version": "v2",
                            "ports": [f"{fa_port}:{fa_port}"],
                            "health_url": f"http://127.0.0.1:{fa_port}/health",
                            "mem_mb": 512,
                        },
                    )
                )
                assert httpx.get(f"http://127.0.0.1:{fa_port}/health", timeout=3.0).json()["version"] == "v2"

                # explicit rollback -> v1
                rb_fa = _extract_tool_json(
                    await session.call_tool("mi9_rollback_project", {"slug": "mcp-fastapi", "version": "v1"})
                )
                assert rb_fa["project"]["version"] == "v1"
                assert httpx.get(f"http://127.0.0.1:{fa_port}/health", timeout=3.0).json()["version"] == "v1"

                # broken v3 triggers auto-rollback back to v1
                (fa_src / "main.py").write_text("raise RuntimeError('broken-v3-crash')\n", encoding="utf-8")
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_upload_project",
                        {"slug": "mcp-fastapi", "local_path": str(fa_src), "version": "v3"},
                    )
                )
                fail_fa3 = await session.call_tool(
                    "mi9_deploy_project",
                    {
                        "slug": "mcp-fastapi",
                        "name": "MCP FastAPI Service",
                        "project_type": "api",
                        "runtime": "script",
                        "version": "v3",
                        "ports": [f"{fa_port}:{fa_port}"],
                        "health_url": f"http://127.0.0.1:{fa_port}/health",
                        "mem_mb": 512,
                    },
                )
                assert fail_fa3.is_error is True
                st_fa = _extract_tool_json(
                    await session.call_tool("mi9_get_project_status", {"slug": "mcp-fastapi"})
                )
                assert st_fa["project"]["version"] == "v1"
                assert httpx.get(f"http://127.0.0.1:{fa_port}/health", timeout=3.0).json()["version"] == "v1"

                # ================================================================
                # STACK 3: Node.js App (v1 -> v2 -> rollback v1)
                # ================================================================
                node_port = pick_port()
                node_src = tmp_path / "node-src"
                node_src.mkdir()
                (node_src / "package.json").write_text(
                    json.dumps(
                        {
                            "name": "mcp-node-app",
                            "version": "1.0.0",
                            "main": "server.js",
                            "scripts": {"start": "node server.js"},
                        }
                    ),
                    encoding="utf-8",
                )
                (node_src / "server.js").write_text(
                    "const http = require('http');\n"
                    "const port = parseInt(process.env.PORT || '8090', 10);\n"
                    "const srv = http.createServer((req, res) => {\n"
                    "  res.writeHead(200, {'Content-Type': 'application/json'});\n"
                    "  res.end(JSON.stringify({ ok: true, stack: 'node', version: 'v1', tag: process.env.APP_TAG || '' }));\n"
                    "});\n"
                    "srv.listen(port, '127.0.0.1', () => console.log('NODE_V1_READY', port));\n",
                    encoding="utf-8",
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_upload_project",
                        {"slug": "mcp-node", "local_path": str(node_src), "version": "v1"},
                    )
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_set_project_env",
                        {"slug": "mcp-node", "env_json": json.dumps({"APP_TAG": "mi9-node-prod"})},
                    )
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_deploy_project",
                        {
                            "slug": "mcp-node",
                            "name": "MCP Node App",
                            "project_type": "node",
                            "runtime": "script",
                            "version": "v1",
                            "ports": [f"{node_port}:{node_port}"],
                            "health_url": f"http://127.0.0.1:{node_port}/health",
                            "mem_mb": 256,
                        },
                    )
                )
                deployed_slugs.append("mcp-node")
                rn1 = httpx.get(f"http://127.0.0.1:{node_port}/health", timeout=3.0).json()
                assert rn1 == {"ok": True, "stack": "node", "version": "v1", "tag": "mi9-node-prod"}

                (node_src / "server.js").write_text(
                    (node_src / "server.js").read_text(encoding="utf-8").replace("'v1'", "'v2'"),
                    encoding="utf-8",
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_upload_project",
                        {"slug": "mcp-node", "local_path": str(node_src), "version": "v2"},
                    )
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_deploy_project",
                        {
                            "slug": "mcp-node",
                            "name": "MCP Node App",
                            "project_type": "node",
                            "runtime": "script",
                            "version": "v2",
                            "ports": [f"{node_port}:{node_port}"],
                            "health_url": f"http://127.0.0.1:{node_port}/health",
                            "mem_mb": 256,
                        },
                    )
                )
                assert httpx.get(f"http://127.0.0.1:{node_port}/health", timeout=3.0).json()["version"] == "v2"
                _extract_tool_json(
                    await session.call_tool("mi9_rollback_project", {"slug": "mcp-node", "version": "v1"})
                )
                assert httpx.get(f"http://127.0.0.1:{node_port}/health", timeout=3.0).json()["version"] == "v1"

                # ================================================================
                # STACK 4: React Website (npm run build -> dist/ SPA -> rollback)
                # ================================================================
                web_port = pick_port()
                react_src = tmp_path / "react-src"
                react_src.mkdir()
                (react_src / "package.json").write_text(
                    json.dumps(
                        {
                            "name": "mcp-react-site",
                            "version": "1.0.0",
                            "dependencies": {"react": "^18.3.1"},
                            "scripts": {"build": "node build.cjs"},
                        }
                    ),
                    encoding="utf-8",
                )
                (react_src / "build.cjs").write_text(
                    "const fs = require('fs');\n"
                    "const path = require('path');\n"
                    "fs.mkdirSync('dist/assets', { recursive: true });\n"
                    "fs.writeFileSync('dist/assets/app.js', 'console.log(\"MI9_REACT_V1\");');\n"
                    "fs.writeFileSync('dist/index.html', '<!doctype html><html><body><div id=\"root\" data-ver=\"v1\">MI9 React v1</div><script src=\"/assets/app.js\"></script></body></html>');\n",
                    encoding="utf-8",
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_upload_project",
                        {"slug": "mcp-react", "local_path": str(react_src), "version": "v1"},
                    )
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_deploy_project",
                        {
                            "slug": "mcp-react",
                            "name": "MCP React Site",
                            "project_type": "web",
                            "runtime": "script",
                            "version": "v1",
                            "ports": [f"{web_port}:{web_port}"],
                            "health_url": f"http://127.0.0.1:{web_port}/",
                            "mem_mb": 256,
                        },
                    )
                )
                deployed_slugs.append("mcp-react")
                html1 = httpx.get(f"http://127.0.0.1:{web_port}/", timeout=3.0)
                assert html1.status_code == 200 and "MI9 React v1" in html1.text
                js1 = httpx.get(f"http://127.0.0.1:{web_port}/assets/app.js", timeout=3.0)
                assert js1.status_code == 200 and "MI9_REACT_V1" in js1.text

                (react_src / "build.cjs").write_text(
                    (react_src / "build.cjs").read_text(encoding="utf-8").replace("v1", "v2").replace("V1", "V2"),
                    encoding="utf-8",
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_upload_project",
                        {"slug": "mcp-react", "local_path": str(react_src), "version": "v2"},
                    )
                )
                _extract_tool_json(
                    await session.call_tool(
                        "mi9_deploy_project",
                        {
                            "slug": "mcp-react",
                            "name": "MCP React Site",
                            "project_type": "web",
                            "runtime": "script",
                            "version": "v2",
                            "ports": [f"{web_port}:{web_port}"],
                            "health_url": f"http://127.0.0.1:{web_port}/",
                            "mem_mb": 256,
                        },
                    )
                )
                assert "MI9 React v2" in httpx.get(f"http://127.0.0.1:{web_port}/", timeout=3.0).text
                _extract_tool_json(
                    await session.call_tool("mi9_rollback_project", {"slug": "mcp-react", "version": "v1"})
                )
                assert "MI9 React v1" in httpx.get(f"http://127.0.0.1:{web_port}/", timeout=3.0).text

                # ================================================================
                # STACK 5: Real PostgreSQL App (FastAPI + psycopg2-binary -> real PG)
                # ================================================================
                pg_url = os.environ.get(
                    "MI9_TEST_PG_URL",
                    "postgresql://mi9_test:mi9_test_pw@127.0.0.1:5432/mi9_test_db",
                )
                if os.environ.get("MI9_REQUIRE_PG") == "1":
                    assert _postgres_reachable(pg_url), f"PostgreSQL required at {pg_url} but unreachable"
                if _postgres_reachable(pg_url):
                    pg_port = pick_port()
                    pg_src = tmp_path / "pg-app-src"
                    pg_src.mkdir()
                    (pg_src / "requirements.txt").write_text(
                        "fastapi\nuvicorn\npsycopg2-binary\n", encoding="utf-8"
                    )
                    (pg_src / "main.py").write_text(
                        "import os\n"
                        "import psycopg2\n"
                        "from fastapi import FastAPI\n"
                        "app = FastAPI()\n"
                        "DSN = os.environ['DATABASE_URL']\n"
                        "@app.on_event('startup')\n"
                        "def init_db():\n"
                        "    with psycopg2.connect(DSN) as conn:\n"
                        "        with conn.cursor() as cur:\n"
                        "            cur.execute('CREATE TABLE IF NOT EXISTS mi9_e2e_items (id SERIAL PRIMARY KEY, label TEXT NOT NULL, ver TEXT NOT NULL)')\n"
                        "        conn.commit()\n"
                        "@app.get('/health')\n"
                        "def health():\n"
                        "    with psycopg2.connect(DSN) as conn:\n"
                        "        with conn.cursor() as cur:\n"
                        "            cur.execute('SELECT 1')\n"
                        "            one = cur.fetchone()[0]\n"
                        "    return {'ok': one == 1, 'version': 'v1'}\n"
                        "@app.post('/items')\n"
                        "def add_item(label: str):\n"
                        "    with psycopg2.connect(DSN) as conn:\n"
                        "        with conn.cursor() as cur:\n"
                        "            cur.execute('INSERT INTO mi9_e2e_items (label, ver) VALUES (%s, %s) RETURNING id', (label, 'v1'))\n"
                        "            row_id = cur.fetchone()[0]\n"
                        "        conn.commit()\n"
                        "    return {'id': row_id, 'label': label}\n"
                        "@app.get('/items')\n"
                        "def list_items():\n"
                        "    with psycopg2.connect(DSN) as conn:\n"
                        "        with conn.cursor() as cur:\n"
                        "            cur.execute('SELECT id, label, ver FROM mi9_e2e_items ORDER BY id DESC LIMIT 10')\n"
                        "            rows = [{'id': r[0], 'label': r[1], 'ver': r[2]} for r in cur.fetchall()]\n"
                        "    return {'items': rows}\n",
                        encoding="utf-8",
                    )
                    _extract_tool_json(
                        await session.call_tool(
                            "mi9_upload_project",
                            {"slug": "mcp-pg-app", "local_path": str(pg_src), "version": "v1"},
                        )
                    )
                    _extract_tool_json(
                        await session.call_tool(
                            "mi9_set_project_env",
                            {"slug": "mcp-pg-app", "env_json": json.dumps({"DATABASE_URL": pg_url})},
                        )
                    )
                    dep_pg1 = _extract_tool_json(
                        await session.call_tool(
                            "mi9_deploy_project",
                            {
                                "slug": "mcp-pg-app",
                                "name": "MCP Postgres App",
                                "project_type": "api",
                                "runtime": "script",
                                "version": "v1",
                                "ports": [f"{pg_port}:{pg_port}"],
                                "health_url": f"http://127.0.0.1:{pg_port}/health",
                                "mem_mb": 512,
                            },
                        )
                    )
                    deployed_slugs.append("mcp-pg-app")
                    assert dep_pg1["project"]["status"] == "running"
                    assert httpx.post(f"http://127.0.0.1:{pg_port}/items?label=pg-ok", timeout=3.0).status_code == 200
                    items = httpx.get(f"http://127.0.0.1:{pg_port}/items", timeout=3.0).json()["items"]
                    assert any(it["label"] == "pg-ok" for it in items)

                    # v2 & rollback v1
                    (pg_src / "main.py").write_text(
                        (pg_src / "main.py").read_text(encoding="utf-8").replace("'v1'", "'v2'"),
                        encoding="utf-8",
                    )
                    _extract_tool_json(
                        await session.call_tool(
                            "mi9_upload_project",
                            {"slug": "mcp-pg-app", "local_path": str(pg_src), "version": "v2"},
                        )
                    )
                    _extract_tool_json(
                        await session.call_tool(
                            "mi9_deploy_project",
                            {
                                "slug": "mcp-pg-app",
                                "name": "MCP Postgres App",
                                "project_type": "api",
                                "runtime": "script",
                                "version": "v2",
                                "ports": [f"{pg_port}:{pg_port}"],
                                "health_url": f"http://127.0.0.1:{pg_port}/health",
                                "mem_mb": 512,
                            },
                        )
                    )
                    assert httpx.get(f"http://127.0.0.1:{pg_port}/health", timeout=3.0).json()["version"] == "v2"
                    _extract_tool_json(
                        await session.call_tool("mi9_rollback_project", {"slug": "mcp-pg-app", "version": "v1"})
                    )
                    assert httpx.get(f"http://127.0.0.1:{pg_port}/health", timeout=3.0).json()["version"] == "v1"

                # Verify all deployed projects are registered & queryable + alerts accessible via MCP
                listed = _extract_tool_json(await session.call_tool("mi9_list_projects", {}))
                registered_slugs = {p["slug"] for p in listed["projects"]}
                assert set(deployed_slugs).issubset(registered_slugs)

                alerts = _extract_tool_json(await session.call_tool("mi9_list_alerts", {}))
                assert "alerts" in alerts
                # Auto-rollback on mcp-fastapi v3 generated a real critical deploy alert!
                assert any(a["source"] == "deploy:mcp-fastapi" for a in alerts["alerts"])
            finally:
                with httpx.Client(base_url=base_url, timeout=10.0) as admin_cli:
                    lr = admin_cli.post("/api/auth/login", json={"username": "admin", "password": admin_pwd})
                    csrf_tok = lr.json().get("csrf_token", "")
                    for slug in deployed_slugs:
                        try:
                            admin_cli.post(
                                f"/api/workloads/wl-{slug}/stop",
                                headers={"X-MI9-CSRF": csrf_tok},
                            )
                        except Exception:
                            pass
