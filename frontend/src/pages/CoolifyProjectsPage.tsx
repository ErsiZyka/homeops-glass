import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
  Eye,
  EyeOff,
} from "lucide-react";
import { apiFetch, copyToClipboard, safeHref } from "../lib/api";
import { GlassOrbIcon, StatusPill } from "../components/GlassPrimitives";
import { ConfirmModal } from "../components/ConfirmModal";
import type { AgentKitInfo, CoolifyOverview, CoolifyResource, ManagedProject } from "../types";

export function CoolifyProjectsPage({
  onToast,
  onOpenDrawer,
}: {
  onToast: (msg: string) => void;
  onOpenDrawer: (title: string, lines: string[], refresh?: () => void) => void;
}) {
  const [coolify, setCoolify] = useState<CoolifyOverview | null>(null);
  const [kindFilter, setKindFilter] = useState<"all" | "application" | "service" | "database">("all");
  const [projects, setProjects] = useState<ManagedProject[]>([]);
  const [loadError, setLoadError] = useState("");
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const [kitOpen, setKitOpen] = useState(false);
  const [kitLoading, setKitLoading] = useState(false);
  const [kitError, setKitError] = useState("");
  const [kitInfo, setKitInfo] = useState<AgentKitInfo | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const [envModal, setEnvModal] = useState<{
    uuid: string;
    name: string;
    envs: { key: string; value: string }[];
  } | null>(null);
  const [projEnvModal, setProjEnvModal] = useState<{
    slug: string;
    name: string;
    envs: { key: string; value: string }[];
  } | null>(null);
  const [savingProjEnv, setSavingProjEnv] = useState(false);
  const [revealedEnvs, setRevealedEnvs] = useState<Record<string, boolean>>({});
  const [newEnvKey, setNewEnvKey] = useState("");
  const [newEnvVal, setNewEnvVal] = useState("");

  const [stopConfirm, setStopConfirm] = useState<CoolifyResource | null>(null);
  const [rollbackConfirm, setRollbackConfirm] = useState<ManagedProject | null>(null);
  const [deleteConfirm, setDeleteConfirm] = useState<ManagedProject | null>(null);

  const copyTimerRef = useRef<number | null>(null);

  const loadAll = useCallback(async () => {
    setLoadError("");
    try {
      const [coolData, projData] = await Promise.all([
        apiFetch<CoolifyOverview>("/api/coolify/overview"),
        apiFetch<{ projects: ManagedProject[] }>("/api/projects"),
      ]);
      setCoolify(coolData);
      setProjects(projData.projects);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Errore caricamento Coolify/progetti");
    }
  }, []);

  useEffect(() => {
    void loadAll();
    return () => {
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    };
  }, [loadAll]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setEnvModal(null);
        setKitOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const filteredResources = useMemo(() => {
    const list = coolify?.resources || [];
    return kindFilter === "all" ? list : list.filter((r) => r.kind === kindFilter);
  }, [coolify, kindFilter]);

  async function handleCoolifyAction(
    res: CoolifyResource,
    action: "start" | "stop" | "restart" | "deploy"
  ) {
    setBusyKey(`c:${res.uuid}`);
    try {
      await apiFetch(`/api/coolify/resources/${encodeURIComponent(res.uuid)}/${action}?kind=${res.kind}`, {
        method: "POST",
      });
      onToast(`Coolify '${res.name}': ${action}`);
      await loadAll();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore Coolify");
    } finally {
      setBusyKey(null);
    }
  }

  async function openCoolifyLogs(res: CoolifyResource) {
    const fetchLogs = async () => {
      try {
        const data = await apiFetch<{ lines: string[] }>(
          `/api/coolify/resources/${encodeURIComponent(res.uuid)}/logs?kind=${res.kind}`
        );
        onOpenDrawer(`Coolify: ${res.name}`, data.lines, () => void fetchLogs());
      } catch (err) {
        onToast(err instanceof Error ? err.message : "Errore lettura log Coolify");
      }
    };
    await fetchLogs();
  }

  async function openCoolifyEnvs(res: CoolifyResource) {
    try {
      const data = await apiFetch<{ envs: { key: string; value: string }[] }>(
        `/api/coolify/resources/${encodeURIComponent(res.uuid)}/envs`
      );
      setRevealedEnvs({});
      setEnvModal({ uuid: res.uuid, name: res.name, envs: data.envs });
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore lettura env");
    }
  }

  async function saveCoolifyEnv(e: React.FormEvent) {
    e.preventDefault();
    if (!envModal || !newEnvKey.trim()) return;
    try {
      await apiFetch(`/api/coolify/resources/${encodeURIComponent(envModal.uuid)}/envs`, {
        method: "POST",
        body: JSON.stringify({ key: newEnvKey.trim(), value: newEnvVal }),
      });
      const updated = await apiFetch<{ envs: { key: string; value: string }[] }>(
        `/api/coolify/resources/${encodeURIComponent(envModal.uuid)}/envs`
      );
      setEnvModal({ ...envModal, envs: updated.envs });
      setNewEnvKey("");
      setNewEnvVal("");
      onToast("Variabile salvata su Coolify");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore salvataggio env");
    }
  }

  async function openProjectEnv(p: ManagedProject) {
    try {
      const data = await apiFetch<{ slug: string; env: { key: string; value: string }[] }>(
        `/api/projects/${encodeURIComponent(p.slug)}/env`
      );
      setRevealedEnvs({});
      setNewEnvKey("");
      setNewEnvVal("");
      setProjEnvModal({ slug: p.slug, name: p.name, envs: data.env });
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore lettura .env progetto");
    }
  }

  async function saveProjectEnvEntry(e: React.FormEvent) {
    e.preventDefault();
    if (!projEnvModal || !newEnvKey.trim() || savingProjEnv) return;
    setSavingProjEnv(true);
    try {
      const merged: Record<string, string> = {};
      for (const item of projEnvModal.envs) merged[item.key] = item.value;
      merged[newEnvKey.trim()] = newEnvVal;
      await apiFetch(`/api/projects/${encodeURIComponent(projEnvModal.slug)}/env`, {
        method: "PUT",
        body: JSON.stringify({ env: merged }),
      });
      const updated = Object.entries(merged).map(([key, value]) => ({ key, value }));
      setProjEnvModal({ ...projEnvModal, envs: updated });
      setNewEnvKey("");
      setNewEnvVal("");
      onToast(`.env cifrato aggiornato per '${projEnvModal.slug}'`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore salvataggio .env progetto");
    } finally {
      setSavingProjEnv(false);
    }
  }

  async function removeProjectEnvKey(keyToRemove: string) {
    if (!projEnvModal || savingProjEnv) return;
    setSavingProjEnv(true);
    try {
      const next = projEnvModal.envs.filter((item) => item.key !== keyToRemove);
      const map: Record<string, string> = {};
      for (const item of next) map[item.key] = item.value;
      await apiFetch(`/api/projects/${encodeURIComponent(projEnvModal.slug)}/env`, {
        method: "PUT",
        body: JSON.stringify({ env: map }),
      });
      setProjEnvModal({ ...projEnvModal, envs: next });
      onToast(`Variabile '${keyToRemove}' rimossa`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore rimozione variabile");
    } finally {
      setSavingProjEnv(false);
    }
  }

  async function handleProjectLogs(slug: string) {
    const fetchLogs = async () => {
      try {
        const data = await apiFetch<{ lines: string[] }>(`/api/agent/projects/${encodeURIComponent(slug)}/logs`);
        onOpenDrawer(`Progetto: ${slug}`, data.lines, () => void fetchLogs());
      } catch (err) {
        onToast(err instanceof Error ? err.message : "Impossibile leggere log progetto");
      }
    };
    await fetchLogs();
  }

  async function confirmProjectRollback(p: ManagedProject) {
    if (!p.previous_version) return;
    setBusyKey(`p:${p.id}`);
    try {
      await apiFetch(`/api/agent/projects/${encodeURIComponent(p.slug)}/rollback`, {
        method: "POST",
        body: JSON.stringify({ version: p.previous_version }),
      });
      onToast(`Rollback ${p.slug} -> ${p.previous_version} completato`);
      setRollbackConfirm(null);
      await loadAll();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore rollback");
    } finally {
      setBusyKey(null);
    }
  }

  async function confirmDeleteProject(id: string, stepUpToken?: string) {
    await apiFetch(`/api/projects/${encodeURIComponent(id)}`, {
      method: "DELETE",
      stepUpToken,
    });
    onToast("Progetto rimosso dal registro");
    setDeleteConfirm(null);
    await loadAll();
  }

  async function openAgentKit() {
    setKitOpen(true);
    setKitLoading(true);
    setKitError("");
    try {
      const info = await apiFetch<AgentKitInfo>("/api/agent/kit");
      setKitInfo(info);
    } catch (err) {
      setKitError(err instanceof Error ? err.message : "Impossibile caricare il Kit Agente");
    } finally {
      setKitLoading(false);
    }
  }

  async function copyText(id: string, text: string) {
    const ok = await copyToClipboard(text);
    if (!ok) {
      onToast("Copia negli appunti non riuscita");
      return;
    }
    setCopiedKey(id);
    onToast("Copiato negli appunti");
    if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => setCopiedKey(null), 1500);
  }

  return (
    <div className="space-y-5">
      {loadError && (
        <div className="glass-panel rounded-2xl px-4 py-3 flex items-center justify-between text-xs border border-rose-400/30 bg-rose-500/10 text-rose-200">
          <span>{loadError}</span>
          <button type="button" onClick={() => void loadAll()} className="px-3 py-1 rounded-full glass-pill">
            Riprova
          </button>
        </div>
      )}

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
          type="button"
          onClick={() => void openAgentKit()}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-full glass-cta text-xs font-medium"
        >
          <Sparkles className="w-3.5 h-3.5" />
          <span>Kit Auto-Deploy Agente AI</span>
        </button>
      </section>

      {/* Coolify Apps, Services & Databases Table */}
      <section className="glass-panel rounded-[22px] overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/10 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold tracking-tight">
            Applicazioni, Servizi & Database Coolify
          </h2>
          <div className="inline-flex flex-wrap rounded-full glass-inner p-1 text-xs">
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
                type="button"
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
        <div className="overflow-x-auto">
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
              {filteredResources.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-zinc-500">
                    Nessuna risorsa Coolify rilevata.
                  </td>
                </tr>
              ) : (
                filteredResources.map((r) => {
                  const isRunning = r.status.toLowerCase().startsWith("running");
                  const isBusy = busyKey === `c:${r.uuid}`;
                  const href = safeHref(r.fqdn);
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
                        {href ? (
                          <a
                            href={href}
                            target="_blank"
                            rel="noopener noreferrer"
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
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleCoolifyAction(r, "deploy")}
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill text-sky-200 disabled:opacity-50"
                          >
                            <Rocket className="w-3 h-3" />
                            <span>Deploy</span>
                          </button>
                          {isRunning ? (
                            <>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => void handleCoolifyAction(r, "restart")}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full glass-pill disabled:opacity-50"
                              >
                                <RotateCw className="w-3 h-3" />
                                <span>Riavvia</span>
                              </button>
                              <button
                                type="button"
                                disabled={isBusy}
                                onClick={() => setStopConfirm(r)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full glass-pill disabled:opacity-50"
                              >
                                <Square className="w-3 h-3" />
                                <span>Ferma</span>
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => void handleCoolifyAction(r, "start")}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full glass-pill disabled:opacity-50"
                            >
                              <Play className="w-3 h-3" />
                              <span>Avvia</span>
                            </button>
                          )}
                          <button
                            type="button"
                            aria-label={`Log Coolify ${r.name}`}
                            onClick={() => void openCoolifyLogs(r)}
                            className="p-1.5 rounded-full glass-pill"
                            title="Log Coolify"
                          >
                            <Terminal className="w-3.5 h-3.5" />
                          </button>
                          {r.kind === "application" && (
                            <button
                              type="button"
                              aria-label={`Variabili ambiente ${r.name}`}
                              onClick={() => void openCoolifyEnvs(r)}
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
                })
              )}
            </tbody>
          </table>
        </div>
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

        {projects.length === 0 ? (
          <div className="glass-panel rounded-[22px] p-8 text-center text-xs text-zinc-500">
            Nessun progetto registrato. Usa il server MCP o <code className="font-mono">mi9ctl push</code> per deployare automaticamente.
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
            {projects.map((p) => {
              const pHref = safeHref(p.url);
              return (
                <div
                  key={p.id}
                  data-testid={`project-card-${p.slug}`}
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
                      {p.description || "Progetto gestito su HomeOps Glass"}
                    </p>
                    <div className="p-2.5 rounded-xl glass-inner font-mono text-xs text-zinc-300 truncate">
                      {p.path}
                    </div>
                  </div>

                  <div className="pt-3 border-t border-white/10 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="text-zinc-500 font-mono">by {p.deployed_by}</span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleProjectLogs(p.slug)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                        title="Vedi log"
                      >
                        <Terminal className="w-3 h-3" />
                        <span>Log</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => void openProjectEnv(p)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                        title="Gestisci .env cifrato"
                      >
                        <SlidersHorizontal className="w-3 h-3" />
                        <span>.env</span>
                      </button>
                      {p.previous_version && (
                        <button
                          type="button"
                          onClick={() => setRollbackConfirm(p)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill text-amber-200"
                          title={`Rollback a ${p.previous_version}`}
                        >
                          <History className="w-3 h-3" />
                          <span>Rollback</span>
                        </button>
                      )}
                      {pHref && (
                        <a
                          href={pHref}
                          target="_blank"
                          rel="noopener noreferrer"
                          aria-label={`Apri ${p.name}`}
                          className="p-1.5 rounded-full glass-pill"
                          title="Apri URL"
                        >
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                      <button
                        type="button"
                        aria-label={`Rimuovi progetto ${p.name}`}
                        onClick={() => setDeleteConfirm(p)}
                        className="p-1.5 rounded-full glass-pill text-zinc-400 hover:text-rose-300"
                        title="Rimuovi dal registro"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Coolify Env Vars Modal */}
      {envModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label={`Variabili ambiente ${envModal.name}`}
        >
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setEnvModal(null)} />
          <div className="relative z-10 w-full max-w-lg rounded-[26px] glass-modal p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Variabili d'ambiente · {envModal.name}</h3>
              <button
                type="button"
                aria-label="Chiudi variabili ambiente"
                onClick={() => setEnvModal(null)}
                className="p-1.5 rounded-full glass-pill"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="max-h-48 overflow-y-auto space-y-1.5 text-xs font-mono">
              {envModal.envs.length === 0 ? (
                <div className="text-zinc-400">Nessuna variabile configurata.</div>
              ) : (
                envModal.envs.map((ev) => {
                  const shown = Boolean(revealedEnvs[ev.key]);
                  return (
                    <div key={ev.key} className="p-2.5 rounded-xl glass-inner flex items-center justify-between gap-2">
                      <span className="text-sky-300 shrink-0">{ev.key}</span>
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="text-zinc-300 truncate">{shown ? ev.value : "••••••••"}</span>
                        <button
                          type="button"
                          aria-label={shown ? `Nascondi ${ev.key}` : `Mostra ${ev.key}`}
                          onClick={() => setRevealedEnvs((p) => ({ ...p, [ev.key]: !p[ev.key] }))}
                          className="p-1 rounded-full glass-pill text-zinc-400 shrink-0"
                        >
                          {shown ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            <form onSubmit={saveCoolifyEnv} className="flex flex-col sm:flex-row gap-2 text-xs">
              <input
                required
                placeholder="KEY"
                value={newEnvKey}
                onChange={(e) => setNewEnvKey(e.target.value)}
                className="sm:w-1/3 px-3 py-2 rounded-xl glass-inner font-mono focus:outline-none"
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
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Kit Auto-Deploy per Agenti AI"
        >
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setKitOpen(false)} />
          <div className="relative z-10 w-full max-w-2xl rounded-[26px] glass-modal p-6 space-y-5 max-h-[90vh] overflow-y-auto">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold tracking-tight">Kit Auto-Deploy per Agenti AI</h3>
                <p className="text-xs text-zinc-400 mt-0.5">
                  Per token scoped revocabili e file MCP pronti usa la sezione Sicurezza & Agenti.
                </p>
              </div>
              <button
                type="button"
                aria-label="Chiudi Kit Auto-Deploy"
                onClick={() => setKitOpen(false)}
                className="p-1.5 rounded-full glass-pill"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {kitLoading && <div className="text-xs text-zinc-400">Caricamento configurazione...</div>}
            {kitError && <div className="text-xs text-rose-300">{kitError}</div>}
            {kitInfo && !kitLoading && (
              <div className="space-y-4 text-xs">
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-zinc-200">Prompt operativo per il Coding Agent</span>
                    <button
                      type="button"
                      onClick={() => void copyText("prompt", kitInfo.agent_prompt)}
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

      {projEnvModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label={`Variabili .env ${projEnvModal.name}`}
        >
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setProjEnvModal(null)} />
          <div className="relative z-10 w-full max-w-lg rounded-[26px] glass-modal p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Variabili .env Cifrate · {projEnvModal.name}</h3>
              <button
                type="button"
                aria-label="Chiudi env progetto"
                onClick={() => setProjEnvModal(null)}
                className="p-1.5 rounded-full glass-pill"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="max-h-56 overflow-y-auto space-y-2 text-xs">
              {projEnvModal.envs.length === 0 ? (
                <div className="p-4 rounded-xl glass-inner text-zinc-400">
                  Nessuna variabile .env salvata per questo progetto.
                </div>
              ) : (
                projEnvModal.envs.map((ev) => {
                  const shown = Boolean(revealedEnvs[ev.key]);
                  return (
                    <div key={ev.key} className="p-2.5 rounded-xl glass-inner flex items-center justify-between gap-2 font-mono">
                      <div className="min-w-0 flex items-center gap-2">
                        <span className="text-sky-300 shrink-0">{ev.key}</span>
                        <span className="text-zinc-300 truncate">{shown ? ev.value : "••••••••"}</span>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          onClick={() => setRevealedEnvs((prev) => ({ ...prev, [ev.key]: !shown }))}
                          className="p-1.5 rounded-full glass-pill text-zinc-400"
                          title={shown ? "Nascondi" : "Mostra valore"}
                        >
                          {shown ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                        </button>
                        <button
                          type="button"
                          disabled={savingProjEnv}
                          onClick={() => void removeProjectEnvKey(ev.key)}
                          className="p-1.5 rounded-full glass-pill text-zinc-400 hover:text-rose-300"
                          title="Rimuovi chiave"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            <form onSubmit={saveProjectEnvEntry} className="flex flex-wrap gap-2 text-xs">
              <input
                required
                placeholder="CHIAVE"
                value={newEnvKey}
                onChange={(e) => setNewEnvKey(e.target.value)}
                className="flex-1 min-w-[120px] px-3 py-2 rounded-xl glass-inner font-mono text-zinc-100 focus:outline-none"
              />
              <input
                required
                placeholder="VALORE"
                value={newEnvVal}
                onChange={(e) => setNewEnvVal(e.target.value)}
                className="flex-1 min-w-[120px] px-3 py-2 rounded-xl glass-inner font-mono text-zinc-100 focus:outline-none"
              />
              <button
                type="submit"
                disabled={savingProjEnv}
                className="px-4 py-2 rounded-full glass-cta font-medium disabled:opacity-50"
              >
                Salva
              </button>
            </form>
          </div>
        </div>
      )}

      <ConfirmModal
        open={Boolean(stopConfirm)}
        title="Ferma Risorsa Coolify"
        message={`Confermi l'arresto di '${stopConfirm?.name}' (${stopConfirm?.kind}) su Coolify?`}
        confirmLabel="Ferma Risorsa"
        onCancel={() => setStopConfirm(null)}
        onConfirm={async () => {
          if (stopConfirm) await handleCoolifyAction(stopConfirm, "stop");
          setStopConfirm(null);
        }}
      />

      <ConfirmModal
        open={Boolean(rollbackConfirm)}
        title="Rollback Release Progetto"
        message={`Ripristinare '${rollbackConfirm?.name}' dalla release ${rollbackConfirm?.version} alla precedente ${rollbackConfirm?.previous_version}?`}
        confirmLabel="Esegui Rollback"
        busy={Boolean(rollbackConfirm && busyKey === `p:${rollbackConfirm.id}`)}
        onCancel={() => setRollbackConfirm(null)}
        onConfirm={() => (rollbackConfirm ? confirmProjectRollback(rollbackConfirm) : undefined)}
      />

      <ConfirmModal
        open={Boolean(deleteConfirm)}
        title="Rimuovi Progetto"
        message={`Eliminare definitivamente '${deleteConfirm?.name}' dal registro progetti?`}
        confirmLabel="Rimuovi Progetto"
        requireStepUp
        stepUpAction="project_delete"
        stepUpResource={deleteConfirm?.id || "*"}
        onCancel={() => setDeleteConfirm(null)}
        onConfirm={(tok) => (deleteConfirm ? confirmDeleteProject(deleteConfirm.id, tok) : undefined)}
      />
    </div>
  );
}
