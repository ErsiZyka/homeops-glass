"""Regression tests for all 9 code review P1/P2 findings (deploy atomicity, data persistence, backups, CSP)."""

from __future__ import annotations

import io
import os
import shutil
import sqlite3
import sys
import tarfile
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from conftest import login_with_csrf  # noqa: E402

os.environ.setdefault("DEMO_MODE", "true")

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.db import db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import hash_password, login_rate_limiter  # noqa: E402
from app.services import agent_deployer, backups_db, orchestrator  # noqa: E402


def _make_tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, content in files.items():
            ti = tarfile.TarInfo(rel)
            ti.size = len(content)
            tf.addfile(ti, io.BytesIO(content))
    return buf.getvalue()


@pytest.fixture()
def rev_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    proj_dir = tmp_path / "projects"
    data_dir = tmp_path / "data"
    proj_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("PROJECTS_DIR", str(proj_dir))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("ALLOWED_FILE_ROOTS", str(proj_dir))
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setattr(db, "_override_path", data_dir / "review_reg.db")
    monkeypatch.setattr(db, "_initialized_paths", set())
    login_rate_limiter._failures.clear()
    get_settings.cache_clear()
    with TestClient(app) as tc:
        yield tc, proj_dir, data_dir
    get_settings.cache_clear()


def test_atomic_reupload_preserves_existing_release_on_failure(rev_env) -> None:
    _, proj_dir, _ = rev_env
    good_tar = _make_tar_gz({"app.py": b"print('GOOD_V1')\n"})
    res = agent_deployer.upload_project_bundle("atomic-app", "good.tar.gz", good_tar, version="v1")
    rel_dir = Path(res["release_path"])
    assert (rel_dir / "app.py").read_text(encoding="utf-8") == "print('GOOD_V1')\n"

    # Re-uploading same v1 with a zip-slip archive must fail AND preserve existing v1 files
    bad_tar = _make_tar_gz({"../../evil.txt": b"boom"})
    with pytest.raises(PermissionError):
        agent_deployer.upload_project_bundle("atomic-app", "evil.tar.gz", bad_tar, version="v1")

    # Also test corrupt bytes archive
    with pytest.raises(Exception):
        agent_deployer.upload_project_bundle("atomic-app", "corrupt.tar.gz", b"not-a-gzip", version="v1")

    assert (rel_dir / "app.py").read_text(encoding="utf-8") == "print('GOOD_V1')\n"
    assert not any(d.name.startswith(".staging_") for d in (proj_dir / "atomic-app" / "releases").iterdir())


@pytest.mark.anyio
async def test_persistent_data_survives_empty_or_seeded_release_and_rollback(rev_env) -> None:
    _, proj_dir, _ = rev_env
    # v1 writes runtime state into current/data/state.db
    v1_tar = _make_tar_gz({"app.py": b"import time\nprint('V1', flush=True)\ntime.sleep(5)\n"})
    agent_deployer.upload_project_bundle("data-app", "v1.tar.gz", v1_tar, version="v1")
    await agent_deployer.deploy_project(
        "data-app",
        {"name": "Data App", "runtime": "script", "type": "python_script", "version": "v1", "entrypoint": "app.py"},
    )
    try:
        cur_data = proj_dir / "data-app" / "current" / "data"
        cur_data.mkdir(parents=True, exist_ok=True)
        (cur_data / "runtime.txt").write_text("user-created-data-123", encoding="utf-8")
        (cur_data / "seed.txt").write_text("customized-by-runtime", encoding="utf-8")

        # v2 ships an empty data/ directory (e.g. gitkeep or empty folder) -> must NOT wipe runtime data
        buf_empty_dir = io.BytesIO()
        with tarfile.open(fileobj=buf_empty_dir, mode="w:gz") as tf:
            dinfo = tarfile.TarInfo("data")
            dinfo.type = tarfile.DIRTYPE
            tf.addfile(dinfo)
            s = b"import time\nprint('V2', flush=True)\ntime.sleep(5)\n"
            finfo = tarfile.TarInfo("app.py")
            finfo.size = len(s)
            tf.addfile(finfo, io.BytesIO(s))
        agent_deployer.upload_project_bundle("data-app", "v2.tar.gz", buf_empty_dir.getvalue(), version="v2")
        await agent_deployer.deploy_project(
            "data-app",
            {"name": "Data App", "runtime": "script", "type": "python_script", "version": "v2", "entrypoint": "app.py"},
        )

        # v3 ships BOTH a new seed file AND tries to overwrite seed.txt -> existing must win, new seed copied
        v3_tar = _make_tar_gz(
            {
                "app.py": b"import time\nprint('V3', flush=True)\ntime.sleep(5)\n",
                "data/seed.txt": b"factory-default-should-not-overwrite",
                "data/new_seed.txt": b"added-by-v3",
            }
        )
        agent_deployer.upload_project_bundle("data-app", "v3.tar.gz", v3_tar, version="v3")
        await agent_deployer.deploy_project(
            "data-app",
            {"name": "Data App", "runtime": "script", "type": "python_script", "version": "v3", "entrypoint": "app.py"},
        )

        persisted = proj_dir / "data-app" / "data"
        assert (persisted / "runtime.txt").read_text(encoding="utf-8") == "user-created-data-123"
        assert (persisted / "seed.txt").read_text(encoding="utf-8") == "customized-by-runtime"
        assert (persisted / "new_seed.txt").read_text(encoding="utf-8") == "added-by-v3"

        # Rollback to v1 still retains persistent data
        await agent_deployer.rollback_project("data-app", "v1")
        cur_after = proj_dir / "data-app" / "current" / "data"
        assert (cur_after / "runtime.txt").read_text(encoding="utf-8") == "user-created-data-123"
        assert (cur_after / "seed.txt").read_text(encoding="utf-8") == "customized-by-runtime"
    finally:
        orchestrator.stop_background_script("wl-data-app")


@pytest.mark.anyio
async def test_invalid_deploy_keeps_active_service_running_and_current_untouched(rev_env) -> None:
    _, proj_dir, _ = rev_env
    v1_tar = _make_tar_gz({"app.py": b"import time\nprint('KEEP_RUNNING', flush=True)\ntime.sleep(15)\n"})
    agent_deployer.upload_project_bundle("keep-alive", "v1.tar.gz", v1_tar, version="v1")
    await agent_deployer.deploy_project(
        "keep-alive",
        {"name": "Keep Alive", "runtime": "script", "type": "python_script", "version": "v1", "entrypoint": "app.py"},
    )
    try:
        alive_before, _ = orchestrator.is_workload_alive("wl-keep-alive")
        assert alive_before is True

        v2_tar = _make_tar_gz({"app.py": b"print('BAD_V2')\n"})
        agent_deployer.upload_project_bundle("keep-alive", "v2.tar.gz", v2_tar, version="v2")

        # Invalid port (8088 reserved) / invalid entrypoint must fail BEFORE stopping running v1 or touching current/
        with pytest.raises(PermissionError):
            await agent_deployer.deploy_project(
                "keep-alive",
                {
                    "name": "Keep Alive",
                    "runtime": "script",
                    "type": "python_script",
                    "version": "v2",
                    "ports": ["8088:8088"],
                    "entrypoint": "app.py",
                },
            )
        with pytest.raises(PermissionError):
            await agent_deployer.deploy_project(
                "keep-alive",
                {
                    "name": "Keep Alive",
                    "runtime": "script",
                    "type": "python_script",
                    "version": "v2",
                    "entrypoint": "../../etc/passwd",
                },
            )

        alive_after, _ = orchestrator.is_workload_alive("wl-keep-alive")
        assert alive_after is True
        assert "KEEP_RUNNING" in (proj_dir / "keep-alive" / "current" / "app.py").read_text(encoding="utf-8")
    finally:
        orchestrator.stop_background_script("wl-keep-alive")


@pytest.mark.anyio
async def test_compose_deploy_uses_unique_project_name_per_slug(rev_env, monkeypatch: pytest.MonkeyPatch) -> None:
    _, proj_dir, _ = rev_env
    compose_tar = _make_tar_gz({"docker-compose.yml": b"services:\n  web:\n    image: alpine:3.20\n"})
    agent_deployer.upload_project_bundle("alpha-web", "alpha.tar.gz", compose_tar, version="v1")

    captured_cmds: list[list[str]] = []

    async def fake_run_cmd(argv, cwd, timeout=180):
        captured_cmds.append(list(argv))
        return 0, "ok", ""

    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()
    monkeypatch.setattr(agent_deployer, "_run_cmd", fake_run_cmd)
    try:
        await agent_deployer.deploy_project(
            "alpha-web",
            {"name": "Alpha Web", "runtime": "docker", "type": "web", "version": "v1"},
        )
    finally:
        monkeypatch.setenv("DEMO_MODE", "true")
        get_settings.cache_clear()

    assert any(
        cmd[:5] == ["docker", "compose", "-p", "mi9-alpha-web", "up"] for cmd in captured_cmds
    ), captured_cmds


def test_partial_postgres_dump_fails_and_restore_reports_manual_requirement(
    rev_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, data_dir = rev_env
    with db.connect() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO backups
               (id, name, database_type, strategy, target, schedule, schedule_cron, last_status, retention_days)
               VALUES ('bkp-pg-test', 'Postgres Test', 'postgresql', 'postgres_docker', 'postgres-main', 'Manuale', '', 'idle', 7)"""
        )

    fake_client = MagicMock()
    fake_container = MagicMock()
    fake_container.id = "pg-cid-1"
    fake_client.containers.get.return_value = fake_container
    fake_client.api.exec_create.return_value = {"Id": "exec-1"}
    fake_client.api.exec_start.return_value = iter([(b"-- partial dump\n", b"pg_dumpall: error: aborted\n")])
    fake_client.api.exec_inspect.return_value = {"ExitCode": 1}

    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()
    monkeypatch.setattr(backups_db.docker, "from_env", lambda timeout=5: fake_client)
    try:
        res = backups_db.run_backup("bkp-pg-test")
        assert res["last_status"] == "failed"
        assert "exit=1" in res["history"][0]["message"]
        assert res["history"][0]["artifact_path"] == ""
        assert not list((data_dir / "backups").glob("postgres_*.sql.gz"))

        # Valid archive WITHOUT recorded SHA-256 in backup_runs must NOT claim SHA-256 was verified
        fake_dump = data_dir / "backups" / "postgres_valid.sql.gz"
        fake_dump.write_bytes(b"valid-archive-bytes")
        rest = backups_db.restore_backup("bkp-pg-test", str(fake_dump))
        assert rest["ok"] is True
        assert rest["restored"] is False
        assert rest["requires_manual_restore"] is True
        assert rest["checksum_verified"] is False
        assert "nessun checksum" in rest["message"].lower()
        assert "sha-256 verificato" not in rest["message"].lower()

        # Valid archive WITH recorded SHA-256 in backup_runs reports checksum_verified=True
        digest = backups_db._sha256_file(fake_dump)
        with db.connect() as conn:
            conn.execute(
                """INSERT INTO backup_runs (backup_id, timestamp, status, size_mb, duration_s, artifact_path, message, sha256)
                   VALUES ('bkp-pg-test', '2026-12-10T00:00:00Z', 'success', 0.01, 0.1, ?, 'ok', ?)""",
                (str(fake_dump), digest),
            )
        rest_ver = backups_db.restore_backup("bkp-pg-test", str(fake_dump))
        assert rest_ver["checksum_verified"] is True
        assert "sha-256 verificato" in rest_ver["message"].lower()
    finally:
        monkeypatch.setenv("DEMO_MODE", "true")
        get_settings.cache_clear()


@pytest.mark.anyio
async def test_missing_entrypoint_and_data_conflict_abort_before_stopping_service(rev_env) -> None:
    client, proj_dir, _ = rev_env
    v1_tar = _make_tar_gz(
        {
            "app.py": b"import time\nprint('ACTIVE_V1', flush=True)\ntime.sleep(15)\n",
            "data/config": b"key=1\n",
        }
    )
    agent_deployer.upload_project_bundle("strict-pre", "v1.tar.gz", v1_tar, version="v1")
    await agent_deployer.deploy_project(
        "strict-pre",
        {"name": "Strict Pre", "runtime": "script", "type": "python_script", "version": "v1", "entrypoint": "app.py"},
    )
    try:
        alive1, _ = orchestrator.is_workload_alive("wl-strict-pre")
        assert alive1 is True

        # 1. Missing entrypoint (missing.py) must fail BEFORE stopping running v1 or touching current/
        v2_missing = _make_tar_gz({"app.py": b"print('V2_NOT_DEPLOYED')\n"})
        agent_deployer.upload_project_bundle("strict-pre", "v2.tar.gz", v2_missing, version="v2")
        dep_404 = client.post(
            "/api/agent/projects/strict-pre/deploy",
            headers={"X-MI9-Key": "changeme-agent-key"},
            json={
                "name": "Strict Pre",
                "runtime": "script",
                "type": "python_script",
                "version": "v2",
                "entrypoint": "missing.py",
            },
        )
        assert dep_404.status_code == 404
        assert orchestrator.is_workload_alive("wl-strict-pre")[0] is True
        assert "ACTIVE_V1" in (proj_dir / "strict-pre" / "current" / "app.py").read_text(encoding="utf-8")

        # 2. File-vs-directory conflict (persistent file data/config vs incoming directory data/config/)
        #    must fail BEFORE stopping running v1 or replacing current/
        v3_conflict = _make_tar_gz(
            {
                "app.py": b"print('V3_CONFLICT')\n",
                "data/config/nested.json": b"{}",
            }
        )
        agent_deployer.upload_project_bundle("strict-pre", "v3.tar.gz", v3_conflict, version="v3")
        dep_400 = client.post(
            "/api/agent/projects/strict-pre/deploy",
            headers={"X-MI9-Key": "changeme-agent-key"},
            json={
                "name": "Strict Pre",
                "runtime": "script",
                "type": "python_script",
                "version": "v3",
                "entrypoint": "app.py",
            },
        )
        assert dep_400.status_code == 400
        assert "Conflitto dati persistenti" in dep_400.json()["detail"]
        assert orchestrator.is_workload_alive("wl-strict-pre")[0] is True
        assert "ACTIVE_V1" in (proj_dir / "strict-pre" / "current" / "app.py").read_text(encoding="utf-8")
        assert (proj_dir / "strict-pre" / "data" / "config").is_file()
        assert not any(
            d.name.startswith(".current_staging_") for d in (proj_dir / "strict-pre").iterdir()
        )
    finally:
        orchestrator.stop_background_script("wl-strict-pre")


def test_docs_csp_allows_swagger_while_api_stays_strict(rev_env) -> None:
    client, _, _ = rev_env
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert "script-src 'self';" in health_resp.headers.get("content-security-policy", "")

    docs_resp = client.get("/api/docs")
    assert docs_resp.status_code == 200
    docs_csp = docs_resp.headers.get("content-security-policy", "")
    assert "https://cdn.jsdelivr.net" in docs_csp
    assert "'unsafe-inline'" in docs_csp


@pytest.mark.anyio
async def test_deploy_captures_final_write_during_stop_when_current_data_is_real_dir(
    rev_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proj_dir, _ = rev_env
    v1_tar = _make_tar_gz({"app.py": b"import time\ntime.sleep(5)\n"})
    agent_deployer.upload_project_bundle("final-write", "v1.tar.gz", v1_tar, version="v1")
    await agent_deployer.deploy_project(
        "final-write",
        {"name": "Final Write", "runtime": "script", "type": "python_script", "version": "v1", "entrypoint": "app.py"},
    )
    try:
        current_dir = proj_dir / "final-write" / "current"
        persistent_data = proj_dir / "final-write" / "data"
        cur_data = current_dir / "data"
        if cur_data.is_symlink():
            cur_data.unlink()
        elif cur_data.exists():
            shutil.rmtree(cur_data)
        cur_data.mkdir(parents=True, exist_ok=True)
        (cur_data / "state.txt").write_text("before-stop", encoding="utf-8")
        persistent_data.mkdir(parents=True, exist_ok=True)
        (persistent_data / "state.txt").write_text("before-stop", encoding="utf-8")

        real_stop = orchestrator.stop_background_script

        def stop_with_shutdown_flush(wid: str) -> bool:
            if wid == "wl-final-write":
                (cur_data / "state.txt").write_text("final-shutdown-write", encoding="utf-8")
            return real_stop(wid)

        monkeypatch.setattr(orchestrator, "stop_background_script", stop_with_shutdown_flush)

        v2_tar = _make_tar_gz(
            {
                "app.py": b"import time\ntime.sleep(5)\n",
                "data/state.txt": b"v2-default",
            }
        )
        agent_deployer.upload_project_bundle("final-write", "v2.tar.gz", v2_tar, version="v2")
        await agent_deployer.deploy_project(
            "final-write",
            {"name": "Final Write", "runtime": "script", "type": "python_script", "version": "v2", "entrypoint": "app.py"},
        )

        assert (persistent_data / "state.txt").read_text(encoding="utf-8") == "final-shutdown-write"
        assert (current_dir / "data" / "state.txt").read_text(encoding="utf-8") == "final-shutdown-write"
    finally:
        orchestrator.stop_background_script("wl-final-write")


@pytest.mark.anyio
async def test_failed_swap_preserves_current_data_and_restarts_previous_workload(
    rev_env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, proj_dir, _ = rev_env
    v1_tar = _make_tar_gz(
        {
            "app.py": b"import time\n# ACTIVE_V1\ntime.sleep(5)\n",
            "data/state.txt": b"keep-me",
        }
    )
    agent_deployer.upload_project_bundle("swap-rec", "v1.tar.gz", v1_tar, version="v1")
    await agent_deployer.deploy_project(
        "swap-rec",
        {"name": "Swap Rec", "runtime": "script", "type": "python_script", "version": "v1", "entrypoint": "app.py"},
    )
    try:
        proj_root = proj_dir / "swap-rec"
        current_dir = proj_root / "current"
        cur_data = current_dir / "data"
        assert cur_data.exists()
        assert (cur_data / "state.txt").read_text(encoding="utf-8") == "keep-me"
        was_symlink = cur_data.is_symlink()
        assert orchestrator.is_workload_alive("wl-swap-rec")[0] is True

        v2_tar = _make_tar_gz({"app.py": b"import time\n# V2_NEW\ntime.sleep(5)\n"})
        agent_deployer.upload_project_bundle("swap-rec", "v2.tar.gz", v2_tar, version="v2")

        orig_rename = Path.rename
        orig_unlink = Path.unlink
        unlinked_paths: list[Path] = []

        def tracked_unlink(self: Path, missing_ok: bool = False) -> None:
            unlinked_paths.append(self)
            orig_unlink(self, missing_ok=missing_ok)

        def fail_staging_rename(self: Path, target: Path) -> Path:
            if self.name.startswith(".current_staging_") and target.name == "current":
                raise OSError("simulated swap failure")
            return orig_rename(self, target)

        monkeypatch.setattr(Path, "unlink", tracked_unlink)
        monkeypatch.setattr(Path, "rename", fail_staging_rename)

        with pytest.raises(OSError, match="simulated swap failure"):
            await agent_deployer.deploy_project(
                "swap-rec",
                {"name": "Swap Rec", "runtime": "script", "type": "python_script", "version": "v2", "entrypoint": "app.py"},
            )

        assert "ACTIVE_V1" in (current_dir / "app.py").read_text(encoding="utf-8")
        assert cur_data.exists()
        assert cur_data.is_symlink() == was_symlink
        assert (cur_data / "state.txt").read_text(encoding="utf-8") == "keep-me"
        assert cur_data.resolve() not in [p.resolve() for p in unlinked_paths if p == cur_data]
        assert cur_data not in unlinked_paths
        assert orchestrator.is_workload_alive("wl-swap-rec")[0] is True
        assert not any(
            d.name.startswith(".current_staging_") or d.name.startswith(".current_old_")
            for d in proj_root.iterdir()
        )
    finally:
        orchestrator.stop_background_script("wl-swap-rec")
