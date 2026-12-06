import { useMemo, useState } from "react";
import { Box, Play, Square, RotateCw, Terminal, Search } from "lucide-react";
import { GlassOrbIcon, StatusPill } from "../components/GlassPrimitives";
import { ConfirmModal } from "../components/ConfirmModal";
import type { DockerContainer } from "../types";

const CRITICAL_CONTAINERS = new Set([
  "coolify",
  "coolify-proxy",
  "coolify-db",
  "coolify-redis",
  "coolify-realtime",
  "mi9-dashboard",
  "postgres-main",
  "redis-cache",
]);

export function DockerPage({
  containers,
  totalRamMb = 16384,
  onAction,
  onOpenLogs,
}: {
  containers: DockerContainer[];
  totalRamMb?: number;
  onAction: (id: string, action: "start" | "stop" | "restart", stepUpToken?: string) => Promise<void>;
  onOpenLogs: (id: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<"all" | "running" | "exited">("all");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [stopConfirm, setStopConfirm] = useState<DockerContainer | null>(null);

  const running = containers.filter((c) => c.status === "running");
  const totalMem = running.reduce((acc, c) => acc + (c.mem_mb || 0), 0);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return containers.filter((c) => {
      const okStatus =
        filter === "all" ||
        (filter === "running" ? c.status === "running" : c.status !== "running");
      const okQuery =
        !q || c.name.toLowerCase().includes(q) || c.image.toLowerCase().includes(q);
      return okStatus && okQuery;
    });
  }, [containers, search, filter]);

  async function triggerAction(c: DockerContainer, action: "start" | "stop" | "restart", stepUpToken?: string) {
    setBusyId(c.id);
    try {
      await onAction(c.id, action, stepUpToken);
      setStopConfirm(null);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5 w-full sm:w-auto">
          <div className="relative flex items-center flex-1 sm:flex-initial">
            <Search className="w-3.5 h-3.5 text-zinc-400 absolute left-3.5" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Cerca container o immagine..."
              className="pl-9 pr-4 py-2 text-xs rounded-full glass-inner text-zinc-100 w-full sm:w-64 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
            />
          </div>
          <div className="inline-flex rounded-full glass-inner p-1 text-xs">
            {(
              [
                ["all", "Tutti"],
                ["running", "Attivi"],
                ["exited", "Fermi"],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => setFilter(k)}
                className={`px-3.5 py-1 rounded-full transition-all ${
                  filter === k ? "glass-pill text-white" : "text-zinc-400"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>
        <div className="px-3.5 py-1.5 rounded-full glass-inner text-xs font-mono tabular-nums text-zinc-400">
          {running.length} attivi · {(totalMem / 1024).toFixed(2)} GB RAM
        </div>
      </div>

      <div className="glass-panel rounded-[22px] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-white/10 text-zinc-400">
                <th className="py-3.5 px-5 font-medium">Container</th>
                <th className="py-3.5 px-4 font-medium">Stato</th>
                <th className="py-3.5 px-4 font-medium">Risorse</th>
                <th className="py-3.5 px-4 font-medium">Porte</th>
                <th className="py-3.5 px-5 font-medium text-right">Controlli</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-zinc-500">
                    Nessun container trovato.
                  </td>
                </tr>
              ) : (
                filtered.map((c) => {
                  const pctRam = c.mem_mb ? Math.min(100, (c.mem_mb / Math.max(1024, totalRamMb)) * 100) : 0;
                  const isBusy = busyId === c.id;
                  return (
                    <tr
                      key={c.id}
                      data-testid={`container-row-${c.name}`}
                      className="hover:bg-white/[0.03] transition-colors"
                    >
                      <td className="py-3.5 px-5">
                        <div className="flex items-center gap-3">
                          <GlassOrbIcon accent={c.status === "running" ? "#38bdf8" : "#71717a"}>
                            <Box className="w-4 h-4" />
                          </GlassOrbIcon>
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              <span className="font-mono font-semibold">{c.name}</span>
                              {c.coolify_managed && (
                                <span className="px-2 py-0.5 rounded-full glass-inner text-xs text-zinc-400">
                                  Coolify
                                </span>
                              )}
                            </div>
                            <div className="text-xs text-zinc-400 font-mono truncate max-w-xs mt-0.5">
                              {c.image}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        <StatusPill status={c.status} />
                      </td>
                      <td className="py-3.5 px-4 font-mono tabular-nums">
                        {c.cpu_percent !== null && c.mem_mb !== null ? (
                          <>
                            <div title={`${pctRam.toFixed(1)}% di ${(totalRamMb / 1024).toFixed(0)} GB`}>
                              {c.cpu_percent.toFixed(1)}% · {c.mem_mb.toFixed(0)} MB
                            </div>
                            <div className="w-24 h-1.5 rounded-full bg-black/30 mt-1.5 overflow-hidden">
                              <div
                                className="h-full rounded-full bg-sky-400"
                                style={{ width: `${pctRam}%` }}
                              />
                            </div>
                          </>
                        ) : (
                          <span className="text-zinc-500">{c.state_text}</span>
                        )}
                      </td>
                      <td className="py-3.5 px-4 font-mono text-zinc-400">
                        {c.ports.length ? c.ports.join(", ") : "—"}
                      </td>
                      <td className="py-3.5 px-5 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          {c.status === "running" ? (
                            <>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => setStopConfirm(c)}
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill disabled:opacity-50"
                              >
                                <Square className="w-3 h-3" />
                                <span>Ferma</span>
                              </button>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => void triggerAction(c, "restart")}
                                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill disabled:opacity-50"
                              >
                                <RotateCw className="w-3 h-3" />
                                <span>Riavvia</span>
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void triggerAction(c, "start")}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill disabled:opacity-50"
                            >
                              <Play className="w-3 h-3" />
                              <span>Avvia</span>
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => onOpenLogs(c.id)}
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill"
                          >
                            <Terminal className="w-3 h-3" />
                            <span>Log</span>
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      <ConfirmModal
        open={Boolean(stopConfirm)}
        title={`Ferma Container '${stopConfirm?.name}'`}
        message={
          stopConfirm && CRITICAL_CONTAINERS.has(stopConfirm.name)
            ? `Attenzione: '${stopConfirm.name}' è un container critico di sistema. Inserisci la password per confermare l'arresto.`
            : `Vuoi arrestare il container '${stopConfirm?.name}'?`
        }
        confirmLabel="Ferma Container"
        requireStepUp={Boolean(stopConfirm && CRITICAL_CONTAINERS.has(stopConfirm.name))}
        stepUpAction="docker_stop"
        stepUpResource={stopConfirm?.id || "*"}
        onCancel={() => setStopConfirm(null)}
        onConfirm={(tok) => (stopConfirm ? triggerAction(stopConfirm, "stop", tok) : undefined)}
      />
    </div>
  );
}
