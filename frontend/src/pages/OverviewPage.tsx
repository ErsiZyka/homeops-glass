import { useState } from "react";
import {
  Cpu,
  HardDrive,
  MemoryStick,
  Monitor,
  Terminal,
  Rocket,
  Bot,
  Sparkles,
  Database,
  Globe,
  ExternalLink,
  ChevronRight,
  Zap,
} from "lucide-react";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from "recharts";
import { GlassOrbIcon, MiniSparkline, StatusPill } from "../components/GlassPrimitives";
import { safeHref } from "../lib/api";
import type {
  AiStatus,
  CoolifyOverview,
  DockerContainer,
  OpsOverview,
  SystemSnapshot,
  TabId,
  TelemetryPoint,
  Workload,
} from "../types";

export function OverviewPage({
  snapshot,
  history,
  containers,
  workloads,
  ops,
  coolify,
  aiStatus,
  onNavigate,
  onRunQuickBackup,
}: {
  snapshot: SystemSnapshot | null;
  history: TelemetryPoint[];
  containers: DockerContainer[];
  workloads: Workload[];
  ops: OpsOverview | null;
  coolify: CoolifyOverview | null;
  aiStatus: AiStatus | null;
  onNavigate: (tab: TabId) => void;
  onRunQuickBackup: () => void;
}) {
  const [showCpu, setShowCpu] = useState(true);
  const [showRam, setShowRam] = useState(true);
  const [showGpu, setShowGpu] = useState(true);

  if (!snapshot) {
    return (
      <div className="glass-panel rounded-[22px] p-8 text-center text-xs text-zinc-400">
        Caricamento telemetria MI9 in corso...
      </div>
    );
  }

  const runningC = containers.filter((c) => c.status === "running").length;
  const runningW = workloads.filter((w) => w.status === "running").length;
  const threads = snapshot.cpu.per_thread;
  const cores = Array.from({ length: Math.max(1, Math.floor(threads.length / 2)) }, (_, i) => ({
    core: i,
    t0: threads[i * 2] ?? 0,
    t1: threads[i * 2 + 1] ?? 0,
  }));

  const coolifyStatus = coolify?.connected
    ? "running"
    : coolify?.mode === "demo"
      ? "idle"
      : "stopped";
  const coolifyMeta = coolify?.connected
    ? `${coolify.resources.length} risorse connesse`
    : coolify?.error || (coolify?.mode === "demo" ? `${coolify.resources.length} risorse (Preview)` : "Non connesso");

  const aiHealth = aiStatus?.online ? "running" : "stopped";
  const aiMeta = aiStatus?.online
    ? `${aiStatus.loaded_models.length} in RAM · ${aiStatus.installed_models.length} installati`
    : "Ollama non raggiungibile";

  const dbOnlineCount = (ops?.databases || []).filter((d) => d.status === "online").length;
  const dbTotalCount = (ops?.databases || []).length;
  const dbHealth = dbTotalCount === 0 ? "idle" : dbOnlineCount === dbTotalCount ? "running" : dbOnlineCount > 0 ? "idle" : "stopped";

  return (
    <div className="space-y-5">
      {/* Hero Node Banner */}
      <section className="glass-panel rounded-[22px] p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3.5 min-w-0">
          <GlassOrbIcon accent="#38bdf8">
            <Cpu className="w-4 h-4" />
          </GlassOrbIcon>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold tracking-tight">
                MI9 Mini PC · {snapshot.server_name}
              </span>
              <span className="text-xs px-2.5 py-0.5 rounded-full font-mono bg-emerald-500/15 text-emerald-300">
                Operativo 24/7
              </span>
            </div>
            <div className="text-xs text-zinc-400 font-mono tabular-nums mt-0.5 truncate">
              {snapshot.cpu.model} · {snapshot.cpu.freq_ghz.toFixed(2)} GHz
              {snapshot.cpu.temp_c !== null ? ` · ${snapshot.cpu.temp_c.toFixed(1)}°C` : ""}
              {snapshot.cpu.power_w !== null ? ` · ${snapshot.cpu.power_w.toFixed(1)}W` : ""} ·{" "}
              {snapshot.os}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button
            onClick={() => onNavigate("terminal")}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full glass-pill"
          >
            <Terminal className="w-3.5 h-3.5" />
            <span>Terminale SSH</span>
          </button>
          <button
            onClick={onRunQuickBackup}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full glass-pill"
          >
            <Zap className="w-3.5 h-3.5" />
            <span>Backup Rapido</span>
          </button>
          <button
            onClick={() => onNavigate("coolify")}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full glass-cta font-medium"
          >
            <Rocket className="w-3.5 h-3.5" />
            <span>Coolify & Progetti</span>
          </button>
        </div>
      </section>

      {/* 4 KPI Glass Cards */}
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="glass-panel glass-panel-interactive rounded-[22px] p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5 text-xs text-zinc-400">
              <GlassOrbIcon accent="#38bdf8">
                <Cpu className="w-4 h-4" />
              </GlassOrbIcon>
              <span>CPU</span>
            </div>
            <span className="text-xs font-mono px-2.5 py-0.5 rounded-full glass-inner tabular-nums">
              {snapshot.cpu.temp_c !== null ? `${snapshot.cpu.temp_c.toFixed(1)}°C` : "Zen 4"}
            </span>
          </div>
          <div>
            <div className="text-2xl font-semibold font-mono tabular-nums tracking-tight">
              {snapshot.cpu.usage_percent.toFixed(1)}%
            </div>
            <div className="text-xs text-zinc-400 font-mono tabular-nums mt-0.5">
              {snapshot.cpu.freq_ghz.toFixed(2)} GHz · {snapshot.cpu.cores}C/{snapshot.cpu.threads}T
            </div>
          </div>
          <MiniSparkline values={history.map((p) => p.cpu)} color="#38bdf8" id="cpu" />
        </div>

        <div className="glass-panel glass-panel-interactive rounded-[22px] p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5 text-xs text-zinc-400">
              <GlassOrbIcon accent="#818cf8">
                <MemoryStick className="w-4 h-4" />
              </GlassOrbIcon>
              <span>RAM {snapshot.memory.total_gb.toFixed(0)} GB</span>
            </div>
            <span className="text-xs font-mono px-2.5 py-0.5 rounded-full glass-inner tabular-nums">
              {snapshot.memory.percent.toFixed(1)}%
            </span>
          </div>
          <div>
            <div className="text-2xl font-semibold font-mono tabular-nums tracking-tight">
              {snapshot.memory.used_gb.toFixed(2)}{" "}
              <span className="text-xs font-normal text-zinc-400">GB</span>
            </div>
            <div className="text-xs text-zinc-400 font-mono tabular-nums mt-0.5">
              {snapshot.memory.available_gb.toFixed(2)} GB liberi
            </div>
          </div>
          <MiniSparkline values={history.map((p) => p.ram)} color="#818cf8" id="ram" />
        </div>

        <div className="glass-panel glass-panel-interactive rounded-[22px] p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5 text-xs text-zinc-400">
              <GlassOrbIcon accent={snapshot.storage.warning ? "#fbbf24" : "#34d399"}>
                <HardDrive className="w-4 h-4" />
              </GlassOrbIcon>
              <span>SSD {snapshot.storage.total_gb.toFixed(0)} GB</span>
            </div>
            <span
              className={`text-xs font-mono px-2.5 py-0.5 rounded-full ${
                snapshot.storage.warning
                  ? "bg-amber-500/15 text-amber-300"
                  : "bg-emerald-500/15 text-emerald-300"
              }`}
            >
              {snapshot.storage.percent.toFixed(1)}%
            </span>
          </div>
          <div>
            <div className="text-2xl font-semibold font-mono tabular-nums tracking-tight">
              {snapshot.storage.used_gb.toFixed(1)}{" "}
              <span className="text-xs font-normal text-zinc-400">GB</span>
            </div>
            <div className="text-xs text-zinc-400 font-mono tabular-nums mt-0.5">
              {snapshot.storage.free_gb.toFixed(1)} GB disponibili
            </div>
          </div>
          <MiniSparkline
            values={history.map(() => snapshot.storage.percent)}
            color={snapshot.storage.warning ? "#fbbf24" : "#34d399"}
            id="ssd"
          />
        </div>

        <div className="glass-panel glass-panel-interactive rounded-[22px] p-4 flex flex-col justify-between gap-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5 text-xs text-zinc-400">
              <GlassOrbIcon accent="#c084fc">
                <Monitor className="w-4 h-4" />
              </GlassOrbIcon>
              <span>Radeon 760M</span>
            </div>
            <span className="text-xs font-mono px-2.5 py-0.5 rounded-full glass-inner">8 CU</span>
          </div>
          <div>
            <div className="text-2xl font-semibold font-mono tabular-nums tracking-tight">
              {snapshot.igpu.load_percent.toFixed(0)}%
            </div>
            <div className="text-xs text-zinc-400 font-mono tabular-nums mt-0.5">
              VRAM {snapshot.igpu.vram_used_mb} / {snapshot.igpu.vram_total_mb} MB
            </div>
          </div>
          <MiniSparkline values={history.map((p) => p.igpu)} color="#c084fc" id="igpu" />
        </div>
      </section>

      {/* Recharts Telemetry + 6C x 2T Matrix */}
      <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 glass-panel rounded-[22px] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold tracking-tight">
                Telemetria Sistema in Tempo Reale
              </h2>
              <div className="text-xs text-zinc-400 font-mono tabular-nums mt-0.5">
                Rete: ↓ {snapshot.network.rx_kbps.toFixed(1)} KB/s · ↑{" "}
                {snapshot.network.tx_kbps.toFixed(1)} KB/s
              </div>
            </div>
            <div className="flex items-center gap-1.5 text-xs">
              <button
                onClick={() => setShowCpu((v) => !v)}
                className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full transition-all ${
                  showCpu ? "glass-pill text-white" : "text-zinc-500"
                }`}
              >
                <span className="w-2 h-2 rounded-full bg-sky-400" />
                CPU
              </button>
              <button
                onClick={() => setShowRam((v) => !v)}
                className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full transition-all ${
                  showRam ? "glass-pill text-white" : "text-zinc-500"
                }`}
              >
                <span className="w-2 h-2 rounded-full bg-indigo-400" />
                RAM
              </button>
              <button
                onClick={() => setShowGpu((v) => !v)}
                className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full transition-all ${
                  showGpu ? "glass-pill text-white" : "text-zinc-500"
                }`}
              >
                <span className="w-2 h-2 rounded-full bg-purple-400" />
                760M
              </button>
            </div>
          </div>

          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={history} margin={{ top: 6, right: 6, left: -24, bottom: 0 }}>
                <defs>
                  <linearGradient id="areaCpu" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#38bdf8" stopOpacity={0.3} />
                    <stop offset="100%" stopColor="#38bdf8" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="areaRam" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#818cf8" stopOpacity={0.25} />
                    <stop offset="100%" stopColor="#818cf8" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="rgba(255,255,255,0.06)" vertical={false} />
                <XAxis
                  dataKey="time"
                  tick={{ fill: "#71717a", fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  domain={[0, 100]}
                  tick={{ fill: "#71717a", fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip
                  contentStyle={{
                    background: "rgba(18, 20, 30, 0.92)",
                    border: "1px solid rgba(255,255,255,0.14)",
                    borderRadius: "14px",
                    fontSize: "12px",
                  }}
                />
                {showRam && (
                  <Area
                    type="monotone"
                    dataKey="ram"
                    name="RAM %"
                    stroke="#818cf8"
                    strokeWidth={2}
                    fill="url(#areaRam)"
                    isAnimationActive={false}
                  />
                )}
                {showCpu && (
                  <Area
                    type="monotone"
                    dataKey="cpu"
                    name="CPU %"
                    stroke="#38bdf8"
                    strokeWidth={2}
                    fill="url(#areaCpu)"
                    isAnimationActive={false}
                  />
                )}
                {showGpu && (
                  <Area
                    type="monotone"
                    dataKey="igpu"
                    name="760M %"
                    stroke="#c084fc"
                    strokeWidth={1.8}
                    strokeDasharray="4 4"
                    fill="transparent"
                    isAnimationActive={false}
                  />
                )}
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 6C x 2T Matrix */}
        <div className="glass-panel rounded-[22px] p-5 flex flex-col justify-between space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold tracking-tight">Matrice Zen 4 (6C × 2T)</h2>
              <p className="text-xs text-zinc-400 mt-0.5">Carico per core fisico</p>
            </div>
            <span className="text-xs font-mono px-2.5 py-0.5 rounded-full glass-inner text-zinc-400">
              {threads.length}T
            </span>
          </div>
          <div className="grid grid-cols-3 gap-2.5">
            {cores.map((c) => (
              <div key={c.core} className="p-2.5 rounded-2xl glass-inner space-y-2">
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className="text-zinc-400">C{c.core}</span>
                  <span className="tabular-nums">{Math.round((c.t0 + c.t1) / 2)}%</span>
                </div>
                <div className="h-10 flex items-end gap-1.5 px-1">
                  <div className="flex-1 h-full rounded-full bg-black/30 flex items-end overflow-hidden">
                    <div
                      className="w-full rounded-full bg-sky-400 transition-all duration-300"
                      style={{ height: `${Math.max(6, c.t0)}%` }}
                    />
                  </div>
                  <div className="flex-1 h-full rounded-full bg-black/30 flex items-end overflow-hidden">
                    <div
                      className="w-full rounded-full bg-indigo-400 transition-all duration-300"
                      style={{ height: `${Math.max(6, c.t1)}%` }}
                    />
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Bottom Stack Health (Real Data) + Quick Links */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-panel rounded-[22px] p-5 space-y-3.5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold tracking-tight">Stato Stack Operativo</h2>
            <span className="text-xs font-mono text-zinc-400">
              {runningC}/{containers.length} container · {runningW} bot
            </span>
          </div>
          <div className="space-y-2">
            {[
              {
                name: "Coolify & Progetti",
                meta: coolifyMeta,
                status: coolifyStatus,
                tab: "coolify" as TabId,
                icon: <Rocket className="w-4 h-4" />,
                color: "#38bdf8",
              },
              {
                name: "Bot Telegram & Script Python",
                meta: `${runningW} / ${workloads.length} servizi attivi`,
                status: runningW > 0 ? "running" : "idle",
                tab: "workloads" as TabId,
                icon: <Bot className="w-4 h-4" />,
                color: "#34d399",
              },
              {
                name: "AI Locale (Ollama)",
                meta: aiMeta,
                status: aiHealth,
                tab: "ai" as TabId,
                icon: <Sparkles className="w-4 h-4" />,
                color: "#c084fc",
              },
              {
                name: "Database & Backup",
                meta: `${dbOnlineCount}/${dbTotalCount} database online`,
                status: dbHealth,
                tab: "ops" as TabId,
                icon: <Database className="w-4 h-4" />,
                color: "#818cf8",
              },
            ].map((row) => (
              <button
                key={row.name}
                onClick={() => onNavigate(row.tab)}
                className="w-full p-2.5 rounded-2xl glass-inner hover:bg-white/5 flex items-center justify-between gap-3 text-left transition-colors"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <GlassOrbIcon accent={row.color}>{row.icon}</GlassOrbIcon>
                  <div className="min-w-0">
                    <div className="text-xs font-medium truncate">{row.name}</div>
                    <div className="text-xs text-zinc-400 font-mono truncate">{row.meta}</div>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <StatusPill status={row.status} />
                  <ChevronRight className="w-4 h-4 text-zinc-500" />
                </div>
              </button>
            ))}
          </div>
        </div>

        <div className="glass-panel rounded-[22px] p-5 space-y-3.5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold tracking-tight">Accesso Rapido Servizi</h2>
            <button
              onClick={() => onNavigate("ops")}
              className="text-xs text-zinc-400 hover:text-zinc-100"
            >
              Gestisci -&gt;
            </button>
          </div>
          <div className="space-y-2.5">
            {(ops?.quick_links || []).slice(0, 4).map((l) => (
              <a
                key={l.id}
                href={safeHref(l.url)}
                target="_blank"
                rel="noopener noreferrer"
                className="p-3 rounded-2xl glass-inner hover:bg-white/5 flex items-center justify-between gap-3 transition-colors"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <GlassOrbIcon accent="#38bdf8">
                    <Globe className="w-4 h-4" />
                  </GlassOrbIcon>
                  <div className="min-w-0">
                    <div className="text-xs font-medium flex items-center gap-2">
                      <span className="truncate">{l.name}</span>
                      <span className="px-2 py-0.5 rounded-full glass-pill text-xs text-zinc-400">
                        {l.category}
                      </span>
                    </div>
                    <div className="text-xs text-zinc-400 font-mono truncate mt-0.5">{l.url}</div>
                  </div>
                </div>
                <span className="p-2 rounded-full glass-pill text-zinc-300 shrink-0">
                  <ExternalLink className="w-3.5 h-3.5" />
                </span>
              </a>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
