import { useEffect, useState } from "react";
import { Activity, Search, Play, Square, RotateCw, Terminal, RefreshCw, Skull } from "lucide-react";
import { apiFetch } from "../lib/api";
import { StatusPill } from "../components/GlassPrimitives";
import { ConfirmModal } from "../components/ConfirmModal";
import type { OsProcess, SystemdService } from "../types";

export function ProcessesPage({
  onToast,
  onOpenDrawer,
}: {
  onToast: (msg: string) => void;
  onOpenDrawer: (title: string, lines: string[]) => void;
}) {
  const [tab, setTab] = useState<"processes" | "systemd">("processes");
  const [search, setSearch] = useState("");
  const [procs, setProcs] = useState<OsProcess[]>([]);
  const [services, setServices] = useState<SystemdService[]>([]);
  const [systemdError, setSystemdError] = useState("");
  const [killTarget, setKillTarget] = useState<OsProcess | null>(null);

  async function loadProcesses(q = search) {
    const res = await apiFetch<{ processes: OsProcess[] }>(
      `/api/processes?search=${encodeURIComponent(q)}`
    );
    setProcs(res.processes);
  }

  async function loadSystemd() {
    const res = await apiFetch<{ available: boolean; error?: string; services: SystemdService[] }>(
      "/api/services/systemd"
    );
    setServices(res.services);
    setSystemdError(res.available ? "" : res.error || "Systemd non disponibile");
  }

  useEffect(() => {
    loadProcesses().catch(() => {});
    loadSystemd().catch(() => {});
  }, []);

  async function confirmSignal() {
    if (!killTarget) return;
    try {
      await apiFetch(`/api/processes/${killTarget.pid}/signal`, {
        method: "POST",
        confirmDestructive: true,
        body: JSON.stringify({ signal: "SIGTERM" }),
      });
      onToast(`Segnale SIGTERM inviato a PID ${killTarget.pid}`);
      setKillTarget(null);
      await loadProcesses();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Impossibile terminare processo");
    }
  }

  async function controlUnit(unit: string, action: "start" | "stop" | "restart") {
    try {
      await apiFetch(`/api/services/systemd/${encodeURIComponent(unit)}/${action}`, {
        method: "POST",
      });
      onToast(`Systemd '${unit}': ${action}`);
      await loadSystemd();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore controllo servizio");
    }
  }

  async function openUnitLogs(unit: string) {
    try {
      const data = await apiFetch<{ lines: string[] }>(
        `/api/services/systemd/${encodeURIComponent(unit)}/logs`
      );
      onOpenDrawer(`journalctl: ${unit}`, data.lines);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore lettura journalctl");
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-full glass-inner p-1 text-xs">
          <button
            onClick={() => setTab("processes")}
            className={`px-4 py-1.5 rounded-full transition-all ${
              tab === "processes" ? "glass-pill text-white" : "text-zinc-400"
            }`}
          >
            Processi OS
          </button>
          <button
            onClick={() => setTab("systemd")}
            className={`px-4 py-1.5 rounded-full transition-all ${
              tab === "systemd" ? "glass-pill text-white" : "text-zinc-400"
            }`}
          >
            Servizi Systemd
          </button>
        </div>

        <div className="flex items-center gap-2">
          {tab === "processes" && (
            <div className="relative flex items-center">
              <Search className="w-3.5 h-3.5 text-zinc-400 absolute left-3.5" />
              <input
                type="text"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  loadProcesses(e.target.value).catch(() => {});
                }}
                placeholder="Filtra processo..."
                className="pl-9 pr-4 py-1.5 text-xs rounded-full glass-inner text-zinc-100 w-56 focus:outline-none"
              />
            </div>
          )}
          <button
            onClick={() => (tab === "processes" ? loadProcesses() : loadSystemd())}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill text-xs"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Aggiorna</span>
          </button>
        </div>
      </div>

      {tab === "processes" ? (
        <div className="glass-panel rounded-[22px] overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-white/10 text-zinc-400">
                <th className="py-3 px-5 font-medium">PID</th>
                <th className="py-3 px-4 font-medium">Nome / Comando</th>
                <th className="py-3 px-4 font-medium">Utente</th>
                <th className="py-3 px-4 font-medium">CPU / RAM</th>
                <th className="py-3 px-5 font-medium text-right">Azione</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {procs.map((p) => (
                <tr key={p.pid} className="hover:bg-white/[0.03]">
                  <td className="py-2.5 px-5 font-mono text-sky-300">{p.pid}</td>
                  <td className="py-2.5 px-4">
                    <div className="font-mono font-medium">{p.name}</div>
                    <div className="text-zinc-500 font-mono truncate max-w-md">{p.command}</div>
                  </td>
                  <td className="py-2.5 px-4 font-mono text-zinc-400">{p.user}</td>
                  <td className="py-2.5 px-4 font-mono tabular-nums">
                    {p.cpu_percent.toFixed(1)}% · {p.mem_mb.toFixed(1)} MB
                  </td>
                  <td className="py-2.5 px-5 text-right">
                    <button
                      onClick={() => setKillTarget(p)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill text-rose-200"
                    >
                      <Skull className="w-3 h-3" />
                      <span>Termina</span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="glass-panel rounded-[22px] overflow-x-auto">
          {systemdError ? (
            <div className="p-6 text-xs text-zinc-400 flex items-center gap-2">
              <Activity className="w-4 h-4 text-amber-300" />
              <span>{systemdError}</span>
            </div>
          ) : (
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-white/10 text-zinc-400">
                  <th className="py-3 px-5 font-medium">Unità Systemd</th>
                  <th className="py-3 px-4 font-medium">Stato</th>
                  <th className="py-3 px-4 font-medium">Descrizione</th>
                  <th className="py-3 px-5 font-medium text-right">Controlli</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/10">
                {services.map((s) => {
                  const isActive = s.active === "active";
                  return (
                    <tr key={s.unit} className="hover:bg-white/[0.03]">
                      <td className="py-3 px-5 font-mono font-medium">{s.unit}</td>
                      <td className="py-3 px-4">
                        <StatusPill status={isActive ? "running" : "stopped"} />
                      </td>
                      <td className="py-3 px-4 text-zinc-400">{s.description}</td>
                      <td className="py-3 px-5 text-right whitespace-nowrap space-x-1.5">
                        {isActive ? (
                          <>
                            <button
                              onClick={() => controlUnit(s.unit, "restart")}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                            >
                              <RotateCw className="w-3 h-3" />
                              <span>Riavvia</span>
                            </button>
                            <button
                              onClick={() => controlUnit(s.unit, "stop")}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                            >
                              <Square className="w-3 h-3" />
                              <span>Ferma</span>
                            </button>
                          </>
                        ) : (
                          <button
                            onClick={() => controlUnit(s.unit, "start")}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                          >
                            <Play className="w-3 h-3" />
                            <span>Avvia</span>
                          </button>
                        )}
                        <button
                          onClick={() => openUnitLogs(s.unit)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                        >
                          <Terminal className="w-3 h-3" />
                          <span>Log</span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}

      <ConfirmModal
        open={Boolean(killTarget)}
        title="Termina Processo"
        message={`Confermi l'invio di SIGTERM al processo '${killTarget?.name}' (PID ${killTarget?.pid})?`}
        confirmLabel="Invia SIGTERM"
        onCancel={() => setKillTarget(null)}
        onConfirm={confirmSignal}
      />
    </div>
  );
}
