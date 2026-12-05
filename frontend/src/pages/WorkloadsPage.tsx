import React, { useMemo, useState } from "react";
import { Bot, Terminal, Play, Square, RotateCw, Clock, Trash2, Zap, X } from "lucide-react";
import { GlassOrbIcon, StatusPill } from "../components/GlassPrimitives";
import type { Workload } from "../types";

export function WorkloadsPage({
  workloads,
  onAction,
  onOpenLogs,
  onCreate,
  onDelete,
}: {
  workloads: Workload[];
  onAction: (id: string, action: "start" | "stop" | "restart" | "run") => void;
  onOpenLogs: (id: string) => void;
  onCreate: (payload: {
    name: string;
    category: "telegram_bot" | "python_script" | "automation";
    runtime: "docker" | "systemd" | "script";
    target: string;
    schedule: string;
    schedule_cron: string;
    auto_restart: boolean;
    resource_limits: { mem_mb?: number };
    description: string;
  }) => Promise<void>;
  onDelete: (id: string) => void;
}) {
  const [filter, setFilter] = useState<"all" | "telegram_bot" | "python_script" | "automation">("all");
  const [modalOpen, setModalOpen] = useState(false);
  const [name, setName] = useState("");
  const [category, setCategory] = useState<"telegram_bot" | "python_script" | "automation">("telegram_bot");
  const [runtime, setRuntime] = useState<"docker" | "systemd" | "script">("script");
  const [target, setTarget] = useState("");
  const [schedule, setSchedule] = useState("Sempre attivo (24/7)");
  const [scheduleCron, setScheduleCron] = useState("");
  const [autoRestart, setAutoRestart] = useState(true);
  const [memMb, setMemMb] = useState("256");
  const [description, setDescription] = useState("");

  const filtered = useMemo(
    () => (filter === "all" ? workloads : workloads.filter((w) => w.category === filter)),
    [workloads, filter]
  );

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    await onCreate({
      name,
      category,
      runtime,
      target,
      schedule,
      schedule_cron: scheduleCron,
      auto_restart: autoRestart,
      resource_limits: memMb ? { mem_mb: Number(memMb) } : {},
      description,
    });
    setModalOpen(false);
    setName("");
    setTarget("");
    setScheduleCron("");
    setDescription("");
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex flex-wrap rounded-full glass-inner p-1 text-xs">
          {(
            [
              ["all", "Tutti"],
              ["telegram_bot", "Bot Telegram"],
              ["python_script", "Script Python"],
              ["automation", "Automazioni"],
            ] as const
          ).map(([k, lbl]) => (
            <button
              key={k}
              onClick={() => setFilter(k)}
              className={`px-3.5 py-1 rounded-full transition-all ${
                filter === k ? "glass-pill text-white" : "text-zinc-400"
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>

        <button
          onClick={() => setModalOpen(true)}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full glass-cta text-xs font-medium"
        >
          <Zap className="w-3.5 h-3.5" />
          <span>Nuovo Bot / Script</span>
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {filtered.map((w) => {
          const accent =
            w.status === "running"
              ? "#34d399"
              : w.status === "idle"
                ? "#fbbf24"
                : "#f87171";
          return (
            <div
              key={w.id}
              className="glass-panel glass-panel-interactive rounded-[22px] overflow-hidden flex flex-col justify-between"
            >
              <div className="p-5 space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    <GlassOrbIcon accent={accent}>
                      {w.category === "telegram_bot" ? (
                        <Bot className="w-4 h-4" />
                      ) : (
                        <Terminal className="w-4 h-4" />
                      )}
                    </GlassOrbIcon>
                    <div className="min-w-0">
                      <h3 className="text-sm font-semibold tracking-tight truncate">{w.name}</h3>
                      <div className="text-xs text-zinc-400 font-mono truncate">
                        {w.runtime} · {w.target}
                        {w.pid ? ` · PID ${w.pid}` : ""}
                      </div>
                    </div>
                  </div>
                  <StatusPill status={w.status} />
                </div>
                <p className="text-xs text-zinc-400 leading-relaxed">
                  {w.description || "Servizio gestito su MI9"}
                </p>
                <div className="flex flex-wrap gap-1.5 text-[11px] font-mono">
                  {w.auto_restart && (
                    <span className="px-2 py-0.5 rounded-full glass-inner text-emerald-300">
                      auto-restart
                    </span>
                  )}
                  {w.schedule_cron && (
                    <span className="px-2 py-0.5 rounded-full glass-inner text-sky-300">
                      cron: {w.schedule_cron}
                    </span>
                  )}
                  {w.resource_limits?.mem_mb && (
                    <span className="px-2 py-0.5 rounded-full glass-inner text-zinc-300">
                      max {w.resource_limits.mem_mb} MB
                    </span>
                  )}
                </div>
              </div>

              <div className="px-5 py-3.5 border-t border-white/10 bg-black/20 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-2 text-zinc-400">
                  <Clock className="w-3.5 h-3.5" />
                  <span>{w.schedule}</span>
                </div>
                <div className="flex items-center gap-1.5">
                  {w.status === "running" ? (
                    <>
                      <button
                        onClick={() => onAction(w.id, "stop")}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill"
                      >
                        <Square className="w-3 h-3" />
                        <span>Ferma</span>
                      </button>
                      <button
                        onClick={() => onAction(w.id, "restart")}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill"
                      >
                        <RotateCw className="w-3 h-3" />
                        <span>Riavvia</span>
                      </button>
                    </>
                  ) : (
                    <button
                      onClick={() => onAction(w.id, w.runtime === "script" ? "start" : "start")}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill"
                    >
                      <Play className="w-3 h-3" />
                      <span>Avvia</span>
                    </button>
                  )}
                  <button
                    onClick={() => onOpenLogs(w.id)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill"
                  >
                    <Terminal className="w-3 h-3" />
                    <span>Log</span>
                  </button>
                  <button
                    onClick={() => onDelete(w.id)}
                    className="p-1.5 rounded-full glass-pill text-zinc-400 hover:text-rose-300"
                    title="Elimina"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setModalOpen(false)} />
          <form
            onSubmit={handleSubmit}
            className="relative z-10 w-full max-w-md rounded-[26px] glass-modal p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Aggiungi Bot Telegram o Script Python</h3>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="p-1.5 rounded-full glass-pill"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <input
                required
                placeholder="Nome servizio (es. Bot Prezzi Amazon)"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              />
              <div className="grid grid-cols-2 gap-2.5">
                <select
                  value={category}
                  onChange={(e) => setCategory(e.target.value as typeof category)}
                  className="px-3 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
                >
                  <option value="telegram_bot" className="bg-zinc-900">Bot Telegram</option>
                  <option value="python_script" className="bg-zinc-900">Script Python</option>
                  <option value="automation" className="bg-zinc-900">Automazione</option>
                </select>
                <select
                  value={runtime}
                  onChange={(e) => setRuntime(e.target.value as typeof runtime)}
                  className="px-3 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
                >
                  <option value="script" className="bg-zinc-900">Script Python (Background)</option>
                  <option value="docker" className="bg-zinc-900">Docker</option>
                  <option value="systemd" className="bg-zinc-900">Systemd</option>
                </select>
              </div>
              <input
                required
                placeholder="Target (path /srv/projects/.../bot.py, container o unit)"
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
              />
              <div className="grid grid-cols-2 gap-2.5">
                <input
                  placeholder="Cron (es. 0 3 * * *)"
                  value={scheduleCron}
                  onChange={(e) => setScheduleCron(e.target.value)}
                  className="px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
                />
                <input
                  placeholder="Limite RAM MB (es. 256)"
                  value={memMb}
                  onChange={(e) => setMemMb(e.target.value)}
                  className="px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
                />
              </div>
              <input
                placeholder="Etichetta frequenza"
                value={schedule}
                onChange={(e) => setSchedule(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              />
              <label className="flex items-center gap-2 text-zinc-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoRestart}
                  onChange={(e) => setAutoRestart(e.target.checked)}
                  className="accent-sky-400"
                />
                <span>Riavvio automatico dopo crash</span>
              </label>
              <textarea
                rows={2}
                placeholder="Descrizione breve..."
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              />
            </div>
            <button type="submit" className="w-full py-2.5 rounded-full glass-cta text-xs font-medium">
              Salva Servizio
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
