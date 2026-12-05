import React, { useEffect, useMemo, useState } from "react";
import {
  Rocket,
  Play,
  Square,
  RotateCw,
  ExternalLink,
  Sparkles,
  Trash2,
  Copy,
  Check,
  FolderGit2,
  Terminal,
  SlidersHorizontal,
  History,
  X,
} from "lucide-react";
import { apiFetch } from "../lib/api";
import { GlassOrbIcon, StatusPill } from "../components/GlassPrimitives";
import type { AgentKitInfo, CoolifyOverview, CoolifyResource, ManagedProject } from "../types";

export function CoolifyProjectsPage({
  onToast,
  onOpenDrawer,
}: {
  onToast: (msg: string) => void;
  onOpenDrawer: (title: string, lines: string[]) => void;
}) {
  const [coolify, setCoolify] = useState<CoolifyOverview | null>(null);
  const [kindFilter, setKindFilter] = useState<"all" | "application" | "service" | "database">("all");
  const [projects, setProjects] = useState<ManagedProject[]>([]);
  const [kitOpen, setKitOpen] = useState(false);
  const [kitInfo, setKitInfo] = useState<AgentKitInfo | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const [envModal, setEnvModal] = useState<{ uuid: string; name: string; envs: { key: string; value: string }[] } | null>(null);
  const [newEnvKey, setNewEnvKey] = useState("");
  const [newEnvVal, setNewEnvVal] = useState("");

  async function loadAll() {
    const [coolData, projData] = await Promise.all([
      apiFetch<CoolifyOverview>("/api/coolify/overview"),
      apiFetch<{ projects: ManagedProject[] }>("/api/projects"),
    ]);
    setCoolify(coolData);
    setProjects(projData.projects);
  }

  useEffect(() => {
    loadAll().catch(() => {});
  }, []);

  const filteredResources = useMemo(() => {
    const list = coolify?.resources || [];
    return kindFilter === "all" ? list : list.filter((r) => r.kind === kindFilter);
  }, [coolify, kindFilter]);

  async function handleCoolifyAction(
    res: CoolifyResource,
    action: "start" | "stop" | "restart" | "deploy"
  ) {
    try {
      await apiFetch(`/api/coolify/resources/${res.uuid}/${action}?kind=${res.kind}`, {
        method: "POST",
      });
      onToast(`Coolify '${res.name}': ${action}`);
      await loadAll();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore Coolify");
    }
  }

  async function openCoolifyLogs(res: CoolifyResource) {
    try {
      const data = await apiFetch<{ lines: string[] }>(
        `/api/coolify/resources/${res.uuid}/logs?kind=${res.kind}`
      );
      onOpenDrawer(`Coolify: ${res.name}`, data.lines);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore lettura log Coolify");
    }
  }

  async function openCoolifyEnvs(res: CoolifyResource) {
    try {
      const data = await apiFetch<{ envs: { key: string; value: string }[] }>(
        `/api/coolify/resources/${res.uuid}/envs`
      );
      setEnvModal({ uuid: res.uuid, name: res.name, envs: data.envs });
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore lettura env");
    }
  }

  async function saveCoolifyEnv(e: React.FormEvent) {
    e.preventDefault();
    if (!envModal || !newEnvKey.trim()) return;
    try {
      await apiFetch(`/api/coolify/resources/${envModal.uuid}/envs`, {
        method: "POST",
        body: JSON.stringify({ key: newEnvKey.trim(), value: newEnvVal }),
      });
      const updated = await apiFetch<{ envs: { key: string; value: string }[] }>(
        `/api/coolify/resources/${envModal.uuid}/envs`
      );
      setEnvModal({ ...envModal, envs: updated.envs });
      setNewEnvKey("");
      setNewEnvVal("");
      onToast("Variabile salvata su Coolify");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore salvataggio env");
    }
  }

  async function handleProjectLogs(slug: string) {
    try {
      const data = await apiFetch<{ lines: string[] }>(`/api/agent/projects/${slug}/logs`);
      onOpenDrawer(`Progetto: ${slug}`, data.lines);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Impossibile leggere log progetto");
    }
  }

  async function handleProjectRollback(p: ManagedProject) {
    if (!p.previous_version) {
      onToast("Nessuna versione precedente disponibile per rollback");
      return;
    }
    try {
      await apiFetch(`/api/agent/projects/${p.slug}/rollback`, {
        method: "POST",
        body: JSON.stringify({ version: p.previous_version }),
      });
      onToast(`Rollback ${p.slug} -> ${p.previous_version} completato`);
      await loadAll();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore rollback");
    }
  }

  async function handleDeleteProject(id: string) {
    try {
      await apiFetch(`/api/projects/${id}`, { method: "DELETE" });
      onToast("Progetto rimosso dal registro");
      await loadAll();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore rimozione");
    }
  }

  async function openAgentKit() {
    setKitOpen(true);
    try {
      const info = await apiFetch<AgentKitInfo>("/api/agent/kit");
      setKitInfo(info);
    } catch {
      // ignore
    }
  }

  function copyText(id: string, text: string) {
    navigator.clipboard?.writeText(text);
    setCopiedKey(id);
    onToast("Copiato negli appunti");
    setTimeout(() => setCopiedKey(null), 1500);
  }

  return (
    <div className="space-y-5">
      {/* Coolify Control Bar */}
      <section className="glass-panel rounded-[22px] p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3.5 min-w-0">
          <GlassOrbIcon accent="#38bdf8">
            <Rocket className="w-4 h-4" />
          </GlassOrbIcon>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold tracking-tight">Integrazione Coolify</span>
              <span
                className={`text-xs px-2.5 py-0.5 rounded-full font-mono ${
                  coolify?.connected
                    ? "bg-emerald-500/15 text-emerald-300"
                    : coolify?.error
                      ? "bg-rose-500/15 text-rose-300"
                      : "bg-sky-500/15 text-sky-300"
                }`}
              >
                {coolify?.connected
                  ? "API Connessa"
                  : coolify?.error
                    ? coolify.error
                    : "Preview (imposta COOLIFY_API_TOKEN)"}
              </span>
            </div>
            <div className="text-xs text-zinc-400 font-mono truncate mt-0.5">
              Endpoint: {coolify?.endpoint || "http://host.docker.internal:8000"}
            </div>
          </div>
        </div>

        <button
          onClick={openAgentKit}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-full glass-cta text-xs font-medium"
        >
          <Sparkles className="w-3.5 h-3.5" />
          <span>Kit Auto-Deploy Agente AI</span>
        </button>
      </section>

      {/* Coolify Apps, Services & Databases Table */}
      <section className="glass-panel rounded-[22px] overflow-x-auto">
        <div className="px-5 py-3.5 border-b border-white/10 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold tracking-tight">
            Applicazioni, Servizi & Database Coolify
          </h2>
          <div className="inline-flex rounded-full glass-inner p-1 text-xs">
            {(
              [
                ["all", "Tutti"],
                ["application", "App"],
                ["service", "Servizi"],
                ["database", "Database"],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                onClick={() => setKindFilter(k)}
                className={`px-3 py-1 rounded-full transition-all ${
                  kindFilter === k ? "glass-pill text-white" : "text-zinc-400"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>
        <table className="w-full text-left border-collapse text-xs">
          <thead>
            <tr className="border-b border-white/10 text-zinc-400">
              <th className="py-3 px-5 font-medium">Risorsa</th>
              <th className="py-3 px-4 font-medium">Stato</th>
              <th className="py-3 px-4 font-medium">Sorgente / Branch</th>
              <th className="py-3 px-4 font-medium">Dominio</th>
              <th className="py-3 px-5 font-medium text-right">Azioni</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/10">
            {filteredResources.map((r) => {
              const isRunning = r.status.toLowerCase().startsWith("running");
              return (
                <tr key={r.uuid} className="hover:bg-white/[0.03] transition-colors">
                  <td className="py-3.5 px-5">
                    <div className="font-mono font-semibold">{r.name}</div>
                    <div className="text-xs text-zinc-400 mt-0.5">
                      {r.kind} · {r.build_pack}
                    </div>
                  </td>
                  <td className="py-3.5 px-4">
                    <StatusPill status={r.status} />
                  </td>
                  <td className="py-3.5 px-4 font-mono text-zinc-400">
                    <div>{r.git_repository || "—"}</div>
                    <div className="text-zinc-500">{r.git_branch}</div>
                  </td>
                  <td className="py-3.5 px-4 font-mono">
                    {r.fqdn ? (
                      <a
                        href={r.fqdn}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-sky-300 hover:underline"
                      >
                        <span>{r.fqdn}</span>
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    ) : (
                      <span className="text-zinc-500">Interno</span>
                    )}
                  </td>
                  <td className="py-3.5 px-5 text-right whitespace-nowrap">
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        onClick={() => handleCoolifyAction(r, "deploy")}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill text-sky-200"
                      >
                        <Rocket className="w-3 h-3" />
                        <span>Deploy</span>
                      </button>
                      {isRunning ? (
                        <>
                          <button
                            onClick={() => handleCoolifyAction(r, "restart")}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full glass-pill"
                          >
                            <RotateCw className="w-3 h-3" />
                            <span>Riavvia</span>
                          </button>
                          <button
                            onClick={() => handleCoolifyAction(r, "stop")}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full glass-pill"
                          >
                            <Square className="w-3 h-3" />
                            <span>Ferma</span>
                          </button>
                        </>
                      ) : (
                        <button
                          onClick={() => handleCoolifyAction(r, "start")}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full glass-pill"
                        >
                          <Play className="w-3 h-3" />
                          <span>Avvia</span>
                        </button>
                      )}
                      <button
                        onClick={() => openCoolifyLogs(r)}
                        className="p-1.5 rounded-full glass-pill"
                        title="Log Coolify"
                      >
                        <Terminal className="w-3.5 h-3.5" />
                      </button>
                      {r.kind === "application" && (
                        <button
                          onClick={() => openCoolifyEnvs(r)}
                          className="p-1.5 rounded-full glass-pill"
                          title="Variabili d'ambiente"
                        >
                          <SlidersHorizontal className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      {/* Managed Projects with Versions, Rollback & Logs */}
      <section className="space-y-3">
        <div className="flex items-center justify-between px-1">
          <div>
            <h2 className="text-sm font-semibold tracking-tight">
              Progetti Gestiti & Versioni (Deploy Agenti)
            </h2>
            <p className="text-xs text-zinc-400">
              Release versionate in <code className="font-mono">/srv/projects/&lt;slug&gt;</code> con rollback e log diretti.
            </p>
          </div>
          <span className="text-xs font-mono text-zinc-400">{projects.length} progetti</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {projects.map((p) => (
            <div
              key={p.id}
              className="glass-panel glass-panel-interactive rounded-[22px] p-5 flex flex-col justify-between gap-4"
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-3 min-w-0">
                    <GlassOrbIcon accent="#a78bfa">
                      <FolderGit2 className="w-4 h-4" />
                    </GlassOrbIcon>
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <h3 className="text-sm font-semibold truncate">{p.name}</h3>
                        <span className="px-2 py-0.5 rounded-full glass-inner text-[11px] font-mono text-sky-300">
                          {p.version || "v1"}
                        </span>
                      </div>
                      <div className="text-xs text-zinc-400 font-mono truncate">
                        {p.runtime} · {p.type}
                        {p.resource_limits?.mem_mb ? ` · ${p.resource_limits.mem_mb} MB` : ""}
                      </div>
                    </div>
                  </div>
                  <StatusPill status={p.status} />
                </div>
                <p className="text-xs text-zinc-400 leading-relaxed">
                  {p.description || "Progetto registrato su MI9"}
                </p>
                <div className="p-2.5 rounded-xl glass-inner font-mono text-xs text-zinc-300 truncate">
                  {p.path}
                </div>
              </div>

              <div className="pt-3 border-t border-white/10 flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="text-zinc-500 font-mono">by {p.deployed_by}</span>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => handleProjectLogs(p.slug)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                    title="Vedi log"
                  >
                    <Terminal className="w-3 h-3" />
                    <span>Log</span>
                  </button>
                  {p.previous_version && (
                    <button
                      onClick={() => handleProjectRollback(p)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill text-amber-200"
                      title={`Rollback a ${p.previous_version}`}
                    >
                      <History className="w-3 h-3" />
                      <span>Rollback</span>
                    </button>
                  )}
                  {p.url && (
                    <a
                      href={p.url}
                      target="_blank"
                      rel="noreferrer"
                      className="p-1.5 rounded-full glass-pill"
                      title="Apri URL"
                    >
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                  <button
                    onClick={() => handleDeleteProject(p.id)}
                    className="p-1.5 rounded-full glass-pill text-zinc-400 hover:text-rose-300"
                    title="Rimuovi dal registro"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Coolify Env Vars Modal */}
      {envModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setEnvModal(null)} />
          <div className="relative z-10 w-full max-w-lg rounded-[26px] glass-modal p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Variabili d'ambiente · {envModal.name}</h3>
              <button onClick={() => setEnvModal(null)} className="p-1.5 rounded-full glass-pill">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="max-h-48 overflow-y-auto space-y-1.5 text-xs font-mono">
              {envModal.envs.length === 0 ? (
                <div className="text-zinc-400">Nessuna variabile configurata.</div>
              ) : (
                envModal.envs.map((ev) => (
                  <div key={ev.key} className="p-2.5 rounded-xl glass-inner flex justify-between gap-3">
                    <span className="text-sky-300">{ev.key}</span>
                    <span className="text-zinc-300 truncate">{ev.value}</span>
                  </div>
                ))
              )}
            </div>
            <form onSubmit={saveCoolifyEnv} className="flex gap-2 text-xs">
              <input
                required
                placeholder="KEY"
                value={newEnvKey}
                onChange={(e) => setNewEnvKey(e.target.value)}
                className="w-1/3 px-3 py-2 rounded-xl glass-inner font-mono focus:outline-none"
              />
              <input
                placeholder="VALUE"
                value={newEnvVal}
                onChange={(e) => setNewEnvVal(e.target.value)}
                className="flex-1 px-3 py-2 rounded-xl glass-inner font-mono focus:outline-none"
              />
              <button type="submit" className="px-4 py-2 rounded-full glass-cta font-medium">
                Salva
              </button>
            </form>
          </div>
        </div>
      )}

      {/* Agent Kit Modal */}
      {kitOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setKitOpen(false)} />
          <div className="relative z-10 w-full max-w-2xl rounded-[26px] glass-modal p-6 space-y-5 max-h-[90vh] overflow-y-auto">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold tracking-tight">Kit Auto-Deploy per Agenti AI</h3>
                <p className="text-xs text-zinc-400 mt-0.5">
                  Per token scoped revocabili e file MCP pronti usa la sezione Sicurezza & Agenti.
                </p>
              </div>
              <button onClick={() => setKitOpen(false)} className="p-1.5 rounded-full glass-pill">
                <X className="w-4 h-4" />
              </button>
            </div>
            {kitInfo && (
              <div className="space-y-4 text-xs">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-zinc-200">Prompt operativo per il Coding Agent</span>
                    <button
                      onClick={() => copyText("prompt", kitInfo.agent_prompt)}
                      className="inline-flex items-center gap-1 px-3 py-1 rounded-full glass-pill"
                    >
                      {copiedKey === "prompt" ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                      <span>Copia prompt</span>
                    </button>
                  </div>
                  <div className="p-3.5 rounded-2xl glass-inner font-mono leading-relaxed text-zinc-300">
                    {kitInfo.agent_prompt}
                  </div>
                </div>
                <div className="p-3.5 rounded-2xl glass-inner space-y-1 text-zinc-400">
                  <div>
                    Endpoint registrazione: <code className="font-mono text-zinc-200">{kitInfo.register_endpoint}</code>
                  </div>
                  <div>
                    Directory server: <code className="font-mono text-zinc-200">{kitInfo.projects_dir}</code>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
