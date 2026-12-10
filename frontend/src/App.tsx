import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, buildWsUrl, requestWsTicket, setUnauthorizedHandler } from "./lib/api";
import { Layout } from "./components/Layout";
import { LoginPage } from "./components/LoginPage";
import { CommandPalette, type CommandAction } from "./components/CommandPalette";
import { LogDrawer } from "./components/LogDrawer";
import { AlertsDrawer } from "./components/AlertsDrawer";
import { OverviewPage } from "./pages/OverviewPage";
import { CoolifyProjectsPage } from "./pages/CoolifyProjectsPage";
import { DockerPage } from "./pages/DockerPage";
import { WorkloadsPage } from "./pages/WorkloadsPage";
import { TerminalPage } from "./pages/TerminalPage";
import { FileManagerPage } from "./pages/FileManagerPage";
import { ProcessesPage } from "./pages/ProcessesPage";
import { AiPage } from "./pages/AiPage";
import { StorageOpsPage } from "./pages/StorageOpsPage";
import { SecurityAgentsPage } from "./pages/SecurityAgentsPage";
import { HardwarePage } from "./pages/HardwarePage";
import type {
  AiStatus,
  AlertItem,
  AuthSession,
  CoolifyOverview,
  DockerContainer,
  OpsOverview,
  SystemSnapshot,
  TabId,
  TelemetryPoint,
  Workload,
} from "./types";

const VALID_TABS: Set<TabId> = new Set([
  "overview",
  "terminal",
  "files",
  "processes",
  "coolify",
  "docker",
  "workloads",
  "ai",
  "ops",
  "security",
  "hardware",
]);

function readTabFromHash(): TabId {
  if (typeof window === "undefined") return "overview";
  const h = window.location.hash.replace(/^#\/?/, "").trim() as TabId;
  return VALID_TABS.has(h) ? h : "overview";
}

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
  const [activeTab, setActiveTabState] = useState<TabId>(() => readTabFromHash());
  const [terminalOpened, setTerminalOpened] = useState(() => readTabFromHash() === "terminal");
  const [cmdOpen, setCmdOpen] = useState(false);
  const [alertsOpen, setAlertsOpen] = useState(false);
  const [toast, setToast] = useState("");
  const [loadError, setLoadError] = useState("");

  const [snapshot, setSnapshot] = useState<SystemSnapshot | null>(null);
  const [history, setHistory] = useState<TelemetryPoint[]>([]);
  const [containers, setContainers] = useState<DockerContainer[]>([]);
  const [workloads, setWorkloads] = useState<Workload[]>([]);
  const [ops, setOps] = useState<OpsOverview | null>(null);
  const [coolify, setCoolify] = useState<CoolifyOverview | null>(null);
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);

  const [drawer, setDrawer] = useState<{
    open: boolean;
    title: string;
    lines: string[];
    refresh?: () => void;
  }>({ open: false, title: "", lines: [] });

  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((msg: string) => {
    if (toastTimerRef.current) {
      window.clearTimeout(toastTimerRef.current);
    }
    setToast(msg);
    toastTimerRef.current = window.setTimeout(() => {
      setToast("");
      toastTimerRef.current = null;
    }, 3800);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    };
  }, []);

  const setActiveTab = useCallback((tab: TabId) => {
    setActiveTabState(tab);
    if (tab === "terminal") setTerminalOpened(true);
    if (typeof window !== "undefined" && window.location.hash !== `#/${tab}`) {
      window.location.hash = `#/${tab}`;
    }
  }, []);

  useEffect(() => {
    const onHash = () => {
      const next = readTabFromHash();
      setActiveTabState(next);
      if (next === "terminal") setTerminalOpened(true);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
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
    setLoadError("");
    const results = await Promise.allSettled([
      apiFetch<SystemSnapshot>("/api/system/overview"),
      apiFetch<{ points: TelemetryPoint[] }>("/api/system/history"),
      apiFetch<{ containers: DockerContainer[] }>("/api/docker/containers"),
      apiFetch<{ workloads: Workload[] }>("/api/workloads"),
      apiFetch<OpsOverview>("/api/ops/overview"),
      apiFetch<CoolifyOverview>("/api/coolify/overview"),
      apiFetch<AiStatus>("/api/ai/status"),
      apiFetch<{ alerts: AlertItem[] }>("/api/alerts"),
    ]);

    const errors: string[] = [];
    if (results[0].status === "fulfilled") setSnapshot(results[0].value);
    else errors.push("telemetria");

    if (results[1].status === "fulfilled") setHistory(results[1].value.points);
    if (results[2].status === "fulfilled") setContainers(results[2].value.containers);
    if (results[3].status === "fulfilled") setWorkloads(results[3].value.workloads);
    if (results[4].status === "fulfilled") setOps(results[4].value);
    else errors.push("storage/backup");

    if (results[5].status === "fulfilled") setCoolify(results[5].value);
    if (results[6].status === "fulfilled") setAiStatus(results[6].value);
    if (results[7].status === "fulfilled") setAlerts(results[7].value.alerts);

    if (errors.length > 0) {
      setLoadError(`Alcune sezioni non hanno risposto (${errors.join(", ")}).`);
    }
  }, []);

  useEffect(() => {
    if (!session) return;
    void loadInitialData();

    let ws: WebSocket | null = null;
    let retryTimer: number | null = null;
    let cancelled = false;
    let attempt = 0;

    const connectWs = async () => {
      if (cancelled || document.hidden) return;
      try {
        const ticket = await requestWsTicket("telemetry");
        if (cancelled || document.hidden) return;
        ws = new WebSocket(buildWsUrl(`/ws/telemetry?ticket=${encodeURIComponent(ticket)}`));
        ws.onopen = () => {
          attempt = 0;
        };
        ws.onmessage = (ev) => {
          try {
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
          } catch {
            // ignore malformed frame
          }
        };
        ws.onclose = (ev) => {
          if (cancelled) return;
          if (ev.code === 1008) {
            setSession(null);
            return;
          }
          if (!document.hidden) {
            attempt = Math.min(attempt + 1, 4);
            const delay = Math.min(30000, 4000 * 2 ** (attempt - 1));
            retryTimer = window.setTimeout(() => void connectWs(), delay);
          }
        };
        ws.onerror = () => {
          ws?.close();
        };
      } catch {
        if (!cancelled && !document.hidden) {
          attempt = Math.min(attempt + 1, 4);
          const delay = Math.min(30000, 4000 * 2 ** (attempt - 1));
          retryTimer = window.setTimeout(() => void connectWs(), delay);
        }
      }
    };

    const onVisibility = () => {
      if (document.hidden) {
        if (retryTimer) {
          clearTimeout(retryTimer);
          retryTimer = null;
        }
        ws?.close();
        ws = null;
      } else if (!ws || ws.readyState === WebSocket.CLOSED) {
        void connectWs();
      }
    };

    document.addEventListener("visibilitychange", onVisibility);
    void connectWs();

    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", onVisibility);
      if (retryTimer) clearTimeout(retryTimer);
      ws?.close();
    };
  }, [session, loadInitialData]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((v) => !v);
      } else if (e.key === "Escape") {
        setCmdOpen(false);
        setAlertsOpen(false);
        setDrawer((d) => ({ ...d, open: false }));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  async function handleContainerAction(
    id: string,
    action: "start" | "stop" | "restart",
    stepUpToken?: string
  ) {
    try {
      await apiFetch(`/api/docker/containers/${id}/${action}`, {
        method: "POST",
        stepUpToken,
      });
      showToast(`Container: ${action}`);
      const res = await apiFetch<{ containers: DockerContainer[] }>("/api/docker/containers");
      setContainers(res.containers);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore container");
      throw err;
    }
  }

  async function openContainerLogs(id: string) {
    const fetchLogs = async () => {
      try {
        const res = await apiFetch<{ name: string; lines: string[] }>(
          `/api/docker/containers/${id}/logs`
        );
        setDrawer({
          open: true,
          title: res.name,
          lines: res.lines,
          refresh: () => void fetchLogs(),
        });
      } catch (err) {
        showToast(err instanceof Error ? err.message : "Impossibile leggere i log");
      }
    };
    await fetchLogs();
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
      try {
        const res = await apiFetch<{ name: string; lines: string[] }>(
          `/api/workloads/${id}/logs`
        );
        setDrawer({
          open: true,
          title: res.name,
          lines: res.lines,
          refresh: () => void fetchLogs(),
        });
      } catch (err) {
        showToast(err instanceof Error ? err.message : "Impossibile leggere i log");
      }
    };
    await fetchLogs();
  }

  async function handleCreateWorkload(payload: {
    name: string;
    category: "telegram_bot" | "python_script" | "automation";
    runtime: "docker" | "systemd" | "script";
    target: string;
    schedule: string;
    schedule_cron: string;
    auto_restart: boolean;
    resource_limits: { mem_mb?: number };
    description: string;
  }) {
    try {
      await apiFetch("/api/workloads", { method: "POST", body: JSON.stringify(payload) });
      showToast("Servizio aggiunto");
      const res = await apiFetch<{ workloads: Workload[] }>("/api/workloads");
      setWorkloads(res.workloads);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore creazione servizio");
      throw err;
    }
  }

  async function handleDeleteWorkload(id: string) {
    try {
      await apiFetch(`/api/workloads/${id}`, { method: "DELETE" });
      showToast("Servizio rimosso");
      const res = await apiFetch<{ workloads: Workload[] }>("/api/workloads");
      setWorkloads(res.workloads);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore eliminazione servizio");
    }
  }

  const handleRunBackup = useCallback(
    async (jobId: string) => {
      try {
        await apiFetch(`/api/ops/backups/${jobId}/run`, { method: "POST" });
        showToast("Backup completato");
        const res = await apiFetch<OpsOverview>("/api/ops/overview");
        setOps(res);
      } catch (err) {
        showToast(err instanceof Error ? err.message : "Errore esecuzione backup");
      }
    },
    [showToast]
  );

  const handleRestoreBackup = useCallback(
    async (jobId: string, stepUpToken?: string) => {
      try {
        const res = await apiFetch<{
          ok: boolean;
          restored?: boolean;
          requires_manual_restore?: boolean;
          message?: string;
        }>(`/api/ops/backups/${jobId}/restore`, {
          method: "POST",
          stepUpToken,
        });
        if (res.requires_manual_restore || res.restored === false) {
          showToast(res.message || "Archivio verificato: richiede ripristino manuale PostgreSQL");
        } else {
          showToast("Backup ripristinato");
        }
        await loadInitialData();
      } catch (err) {
        showToast(err instanceof Error ? err.message : "Errore ripristino");
        throw err;
      }
    },
    [loadInitialData, showToast]
  );

  async function handleCreateBackup(payload: {
    name: string;
    database_type: "sqlite" | "postgresql" | "files";
    strategy: "sqlite_platform" | "postgres_docker" | "tar_dir";
    target: string;
    schedule_cron: string;
    retention_days: number;
  }) {
    try {
      await apiFetch("/api/ops/backups", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      showToast(`Job backup '${payload.name}' creato`);
      const res = await apiFetch<OpsOverview>("/api/ops/overview");
      setOps(res);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore creazione backup");
      throw err;
    }
  }

  async function handleDeleteBackup(jobId: string, stepUpToken?: string) {
    try {
      await apiFetch(`/api/ops/backups/${encodeURIComponent(jobId)}`, {
        method: "DELETE",
        stepUpToken,
      });
      showToast("Job di backup eliminato");
      const res = await apiFetch<OpsOverview>("/api/ops/overview");
      setOps(res);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore eliminazione backup");
      throw err;
    }
  }

  async function handleAddLink(payload: {
    name: string;
    url: string;
    category: string;
    description: string;
  }) {
    try {
      await apiFetch("/api/ops/links", { method: "POST", body: JSON.stringify(payload) });
      showToast("Quick link salvato");
      const res = await apiFetch<OpsOverview>("/api/ops/overview");
      setOps(res);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore salvataggio link");
      throw err;
    }
  }

  async function handleDeleteLink(id: string) {
    try {
      await apiFetch(`/api/ops/links/${id}`, { method: "DELETE" });
      showToast("Quick link eliminato");
      const res = await apiFetch<OpsOverview>("/api/ops/overview");
      setOps(res);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore eliminazione link");
    }
  }

  async function handleAckAlert(id: string) {
    try {
      await apiFetch(`/api/alerts/${id}/ack`, { method: "POST" });
      setAlerts((prev) => prev.filter((a) => a.id !== id));
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore conferma alert");
    }
  }

  async function handleEvaluateAlerts() {
    try {
      const res = await apiFetch<{ alerts: AlertItem[] }>("/api/alerts/evaluate", { method: "POST" });
      setAlerts(res.alerts);
      showToast("Controllo soglie completato");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Errore valutazione soglie");
    }
  }

  async function handleLogout() {
    await apiFetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    setSession(null);
  }

  const firstBackupId = ops?.backups[0]?.id || "bkp-postgres";

  const extraCmdActions = useMemo<CommandAction[]>(
    () => [
      {
        id: "cmd-bkp",
        label: "Esegui Backup rapido ora",
        hint: "Backup",
        run: () => void handleRunBackup(firstBackupId),
      },
      {
        id: "cmd-alerts",
        label: "Apri Centro Notifiche & Alert",
        hint: "Alert",
        run: () => setAlertsOpen(true),
      },
      {
        id: "cmd-refresh",
        label: "Aggiorna tutti i dati della dashboard",
        hint: "Sync",
        run: () => {
          void loadInitialData().then(() => showToast("Dati aggiornati"));
        },
      },
    ],
    [firstBackupId, handleRunBackup, loadInitialData, showToast]
  );

  if (checkingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center text-xs text-zinc-400">
        <AmbientBackdrop />
        <span className="relative z-10">Inizializzazione HomeOps Glass...</span>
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

  const openDrawerWithRefresh = (title: string, lines: string[], refresh?: () => void) => {
    setDrawer({ open: true, title, lines, refresh });
  };

  return (
    <>
      <AmbientBackdrop />
      <div className="relative z-10">
        <Layout
          activeTab={activeTab}
          onSelectTab={setActiveTab}
          session={session}
          uptimeSeconds={snapshot?.uptime_seconds || 0}
          alertCount={alerts.length}
          cpuModel={snapshot?.cpu.model}
          ramTotalGb={snapshot?.memory.total_gb}
          onOpenAlerts={() => setAlertsOpen(true)}
          onOpenCmd={() => setCmdOpen(true)}
          onLogout={handleLogout}
        >
          {loadError && (
            <div className="glass-panel rounded-2xl px-4 py-3 flex items-center justify-between gap-3 text-xs border border-amber-400/30 bg-amber-500/10 text-amber-200">
              <span>{loadError}</span>
              <button
                type="button"
                onClick={() => void loadInitialData()}
                className="px-3 py-1 rounded-full glass-pill text-zinc-100"
              >
                Riprova
              </button>
            </div>
          )}

          {activeTab === "overview" && (
            <OverviewPage
              snapshot={snapshot}
              history={history}
              containers={containers}
              workloads={workloads}
              ops={ops}
              coolify={coolify}
              aiStatus={aiStatus}
              onNavigate={setActiveTab}
              onRunQuickBackup={() => void handleRunBackup(firstBackupId)}
            />
          )}
          {terminalOpened && (
            <div className={activeTab === "terminal" ? "block" : "hidden"}>
              <TerminalPage onToast={showToast} visible={activeTab === "terminal"} />
            </div>
          )}
          {activeTab === "files" && <FileManagerPage onToast={showToast} />}
          {activeTab === "processes" && (
            <ProcessesPage onToast={showToast} onOpenDrawer={openDrawerWithRefresh} />
          )}
          {activeTab === "coolify" && (
            <CoolifyProjectsPage onToast={showToast} onOpenDrawer={openDrawerWithRefresh} />
          )}
          {activeTab === "docker" && (
            <DockerPage
              containers={containers}
              totalRamMb={(snapshot?.memory.total_gb || 16) * 1024}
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
          {activeTab === "ai" && <AiPage onToast={showToast} />}
          {activeTab === "ops" && (
            <StorageOpsPage
              ops={ops}
              onRunBackup={handleRunBackup}
              onRestoreBackup={handleRestoreBackup}
              onCreateBackup={handleCreateBackup}
              onDeleteBackup={handleDeleteBackup}
              onAddLink={handleAddLink}
              onDeleteLink={handleDeleteLink}
              onToast={showToast}
            />
          )}
          {activeTab === "security" && <SecurityAgentsPage onToast={showToast} />}
          {activeTab === "hardware" && <HardwarePage onToast={showToast} />}
        </Layout>
      </div>

      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onNavigate={setActiveTab}
        extraActions={extraCmdActions}
      />

      <AlertsDrawer
        open={alertsOpen}
        alerts={alerts}
        onClose={() => setAlertsOpen(false)}
        onAck={handleAckAlert}
        onEvaluate={handleEvaluateAlerts}
      />

      <LogDrawer
        open={drawer.open}
        title={drawer.title}
        lines={drawer.lines}
        onClose={() => setDrawer((d) => ({ ...d, open: false }))}
        onRefresh={drawer.refresh}
      />

      {toast && (
        <div
          role="status"
          aria-live="polite"
          data-testid="toast"
          className="fixed bottom-5 right-5 left-4 sm:left-auto max-w-[calc(100vw-2rem)] z-50 px-4 py-2.5 rounded-full glass-modal text-xs flex items-center gap-2"
        >
          <span className="w-2 h-2 rounded-full bg-emerald-400 shrink-0" />
          <span className="truncate">{toast}</span>
        </div>
      )}
    </>
  );
}
export default App;
