import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch, buildWsUrl, setUnauthorizedHandler } from "./lib/api";
import { Layout } from "./components/Layout";
import { LoginPage } from "./components/LoginPage";
import { CommandPalette, type CommandAction } from "./components/CommandPalette";
import { LogDrawer } from "./components/LogDrawer";
import { OverviewPage } from "./pages/OverviewPage";
import { CoolifyProjectsPage } from "./pages/CoolifyProjectsPage";
import { DockerPage } from "./pages/DockerPage";
import { WorkloadsPage } from "./pages/WorkloadsPage";
import { TerminalPage } from "./pages/TerminalPage";
import { AiPage } from "./pages/AiPage";
import { StorageOpsPage } from "./pages/StorageOpsPage";
import { HardwarePage } from "./pages/HardwarePage";
import type {
  AuthSession,
  DockerContainer,
  OpsOverview,
  SystemSnapshot,
  TabId,
  TelemetryPoint,
  Workload,
} from "./types";

function AmbientBackdrop() {
  return (
    <div className="fixed inset-0 pointer-events-none overflow-hidden z-0">
      <div
        className="absolute -top-32 -left-24 w-[34rem] h-[34rem] rounded-full blur-3xl opacity-40"
        style={{
          background:
            "radial-gradient(circle, rgba(56, 189, 248, 0.36), transparent 70%)",
        }}
      />
      <div
        className="absolute top-1/4 -right-24 w-[30rem] h-[30rem] rounded-full blur-3xl opacity-35"
        style={{
          background:
            "radial-gradient(circle, rgba(192, 132, 252, 0.34), transparent 70%)",
        }}
      />
      <div
        className="absolute -bottom-32 left-1/3 w-[32rem] h-[32rem] rounded-full blur-3xl opacity-30"
        style={{
          background:
            "radial-gradient(circle, rgba(129, 140, 248, 0.3), transparent 70%)",
        }}
      />
    </div>
  );
}

export function App() {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [activeTab, setActiveTab] = useState<TabId>("overview");
  const [cmdOpen, setCmdOpen] = useState(false);
  const [toast, setToast] = useState("");

  const [snapshot, setSnapshot] = useState<SystemSnapshot | null>(null);
  const [history, setHistory] = useState<TelemetryPoint[]>([]);
  const [containers, setContainers] = useState<DockerContainer[]>([]);
  const [workloads, setWorkloads] = useState<Workload[]>([]);
  const [ops, setOps] = useState<OpsOverview | null>(null);

  const [drawer, setDrawer] = useState<{
    open: boolean;
    title: string;
    lines: string[];
    refresh?: () => void;
  }>({ open: false, title: "", lines: [] });

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => {
      setToast((prev) => (prev === msg ? "" : prev));
    }, 2600);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setSession(null);
    });
    apiFetch<AuthSession>("/api/auth/me")
      .then((s) => setSession(s))
      .catch(() => setSession(null))
      .finally(() => setCheckingAuth(false));
  }, []);

  const loadInitialData = useCallback(async () => {
    const [snap, hist, dockerRes, wlRes, opsRes] = await Promise.all([
      apiFetch<SystemSnapshot>("/api/system/overview"),
      apiFetch<{ points: TelemetryPoint[] }>("/api/system/history"),
      apiFetch<{ containers: DockerContainer[] }>("/api/docker/containers"),
      apiFetch<{ workloads: Workload[] }>("/api/workloads"),
      apiFetch<OpsOverview>("/api/ops/overview"),
    ]);
    setSnapshot(snap);
    setHistory(hist.points);
    setContainers(dockerRes.containers);
    setWorkloads(wlRes.workloads);
    setOps(opsRes);
  }, []);

  useEffect(() => {
    if (!session) return;
    loadInitialData().catch(() => {});

    let ws: WebSocket | null = null;
    let pollTimer: number | null = null;
    try {
      ws = new WebSocket(buildWsUrl("/ws/telemetry"));
      ws.onmessage = (ev) => {
        const snap = JSON.parse(ev.data) as SystemSnapshot;
        setSnapshot(snap);
        setHistory((prev) => {
          const next = [
            ...prev,
            {
              time: snap.timestamp.slice(11, 19),
              cpu: snap.cpu.usage_percent,
              ram: snap.memory.percent,
              igpu: snap.igpu.load_percent,
              net_rx: snap.network.rx_kbps,
              net_tx: snap.network.tx_kbps,
              temp: snap.cpu.temp_c || 0,
            },
          ];
          return next.slice(-40);
        });
      };
      ws.onerror = () => {
        if (!pollTimer) {
          pollTimer = window.setInterval(() => {
            apiFetch<SystemSnapshot>("/api/system/overview").then(setSnapshot).catch(() => {});
          }, 3000);
        }
      };
    } catch {
      pollTimer = window.setInterval(() => {
        apiFetch<SystemSnapshot>("/api/system/overview").then(setSnapshot).catch(() => {});
      }, 3000);
    }

    return () => {
      ws?.close();
      if (pollTimer) clearInterval(pollTimer);
    };
  }, [session, loadInitialData]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((v) => !v);
      } else if (e.key === "Escape") {
        setCmdOpen(false);
        setDrawer((d) => ({ ...d, open: false }));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  async function handleContainerAction(id: string, action: "start" | "stop" | "restart") {
    try {
      await apiFetch(`/api/docker/containers/${id}/${action}`, { method: "POST" });
      showToast(`Container: ${action}`);
      const res = await apiFetch<{ containers: DockerContainer[] }>("/api/docker/containers");
      setContainers(res.containers);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore container");
    }
  }

  async function openContainerLogs(id: string) {
    const fetchLogs = async () => {
      const res = await apiFetch<{ name: string; lines: string[] }>(
        `/api/docker/containers/${id}/logs`
      );
      setDrawer({
        open: true,
        title: res.name,
        lines: res.lines,
        refresh: () => fetchLogs(),
      });
    };
    fetchLogs().catch(() => showToast("Impossibile leggere i log"));
  }

  async function handleWorkloadAction(
    id: string,
    action: "start" | "stop" | "restart" | "run"
  ) {
    try {
      await apiFetch(`/api/workloads/${id}/${action}`, { method: "POST" });
      showToast(`Servizio aggiornato (${action})`);
      const res = await apiFetch<{ workloads: Workload[] }>("/api/workloads");
      setWorkloads(res.workloads);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore servizio");
    }
  }

  async function openWorkloadLogs(id: string) {
    const fetchLogs = async () => {
      const res = await apiFetch<{ name: string; lines: string[] }>(
        `/api/workloads/${id}/logs`
      );
      setDrawer({
        open: true,
        title: res.name,
        lines: res.lines,
        refresh: () => fetchLogs(),
      });
    };
    fetchLogs().catch(() => showToast("Impossibile leggere i log"));
  }

  async function handleCreateWorkload(payload: {
    name: string;
    category: "telegram_bot" | "python_script" | "automation";
    runtime: "docker" | "systemd" | "script";
    target: string;
    schedule: string;
    description: string;
  }) {
    await apiFetch("/api/workloads", { method: "POST", body: JSON.stringify(payload) });
    showToast("Servizio aggiunto");
    const res = await apiFetch<{ workloads: Workload[] }>("/api/workloads");
    setWorkloads(res.workloads);
  }

  async function handleDeleteWorkload(id: string) {
    await apiFetch(`/api/workloads/${id}`, { method: "DELETE" });
    showToast("Servizio rimosso");
    const res = await apiFetch<{ workloads: Workload[] }>("/api/workloads");
    setWorkloads(res.workloads);
  }

  const handleRunBackup = useCallback(
    async (jobId: string) => {
      await apiFetch(`/api/ops/backups/${jobId}/run`, { method: "POST" });
      showToast("Backup completato");
      const res = await apiFetch<OpsOverview>("/api/ops/overview");
      setOps(res);
    },
    [showToast]
  );

  async function handleAddLink(payload: {
    name: string;
    url: string;
    category: string;
    description: string;
  }) {
    await apiFetch("/api/ops/links", { method: "POST", body: JSON.stringify(payload) });
    showToast("Quick link salvato");
    const res = await apiFetch<OpsOverview>("/api/ops/overview");
    setOps(res);
  }

  async function handleDeleteLink(id: string) {
    await apiFetch(`/api/ops/links/${id}`, { method: "DELETE" });
    showToast("Quick link eliminato");
    const res = await apiFetch<OpsOverview>("/api/ops/overview");
    setOps(res);
  }

  async function handleLogout() {
    await apiFetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    setSession(null);
  }

  const extraCmdActions = useMemo<CommandAction[]>(
    () => [
      {
        id: "cmd-bkp",
        label: "Esegui Backup PostgreSQL ora",
        hint: "Backup",
        run: () => handleRunBackup("bkp-postgres"),
      },
      {
        id: "cmd-refresh",
        label: "Aggiorna tutti i dati della dashboard",
        hint: "Sync",
        run: () => {
          loadInitialData();
          showToast("Dati aggiornati");
        },
      },
    ],
    [handleRunBackup, loadInitialData, showToast]
  );

  if (checkingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center text-xs text-zinc-400">
        <AmbientBackdrop />
        <span className="relative z-10">Inizializzazione MI9 Control...</span>
      </div>
    );
  }

  if (!session) {
    return (
      <>
        <AmbientBackdrop />
        <LoginPage onSuccess={(s) => setSession(s)} />
      </>
    );
  }

  return (
    <>
      <AmbientBackdrop />
      <div className="relative z-10">
        <Layout
          activeTab={activeTab}
          onSelectTab={setActiveTab}
          session={session}
          uptimeSeconds={snapshot?.uptime_seconds || 0}
          onOpenCmd={() => setCmdOpen(true)}
          onLogout={handleLogout}
        >
          {activeTab === "overview" && (
            <OverviewPage
              snapshot={snapshot}
              history={history}
              containers={containers}
              workloads={workloads}
              ops={ops}
              onNavigate={setActiveTab}
              onRunQuickBackup={() => handleRunBackup("bkp-postgres")}
            />
          )}
          {activeTab === "coolify" && <CoolifyProjectsPage onToast={showToast} />}
          {activeTab === "docker" && (
            <DockerPage
              containers={containers}
              onAction={handleContainerAction}
              onOpenLogs={openContainerLogs}
            />
          )}
          {activeTab === "workloads" && (
            <WorkloadsPage
              workloads={workloads}
              onAction={handleWorkloadAction}
              onOpenLogs={openWorkloadLogs}
              onCreate={handleCreateWorkload}
              onDelete={handleDeleteWorkload}
            />
          )}
          {activeTab === "terminal" && <TerminalPage />}
          {activeTab === "ai" && <AiPage onToast={showToast} />}
          {activeTab === "ops" && (
            <StorageOpsPage
              ops={ops}
              onRunBackup={handleRunBackup}
              onAddLink={handleAddLink}
              onDeleteLink={handleDeleteLink}
            />
          )}
          {activeTab === "hardware" && <HardwarePage onToast={showToast} />}
        </Layout>
      </div>

      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onNavigate={setActiveTab}
        extraActions={extraCmdActions}
      />

      <LogDrawer
        open={drawer.open}
        title={drawer.title}
        lines={drawer.lines}
        onClose={() => setDrawer((d) => ({ ...d, open: false }))}
        onRefresh={drawer.refresh}
      />

      {toast && (
        <div className="fixed bottom-5 right-5 z-50 px-4 py-2.5 rounded-full glass-modal text-xs flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-emerald-400" />
          <span>{toast}</span>
        </div>
      )}
    </>
  );
}
export default App;
