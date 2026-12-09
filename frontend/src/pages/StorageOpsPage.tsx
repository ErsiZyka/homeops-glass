import React, { useCallback, useEffect, useState } from "react";
import { Database, Play, Globe, ExternalLink, Trash2, Plus, RotateCcw, HardDriveDownload, X } from "lucide-react";
import { apiFetch, safeHref } from "../lib/api";
import { GlassOrbIcon, StatusPill } from "../components/GlassPrimitives";
import { ConfirmModal } from "../components/ConfirmModal";
import type { OpsOverview, PlatformInfo } from "../types";

export function StorageOpsPage({
  ops,
  onRunBackup,
  onRestoreBackup,
  onCreateBackup,
  onDeleteBackup,
  onAddLink,
  onDeleteLink,
  onToast,
}: {
  ops: OpsOverview | null;
  onRunBackup: (jobId: string) => Promise<void>;
  onRestoreBackup: (jobId: string, stepUpToken?: string) => Promise<void>;
  onCreateBackup?: (payload: {
    name: string;
    database_type: "sqlite" | "postgresql" | "files";
    strategy: "sqlite_platform" | "postgres_docker" | "tar_dir";
    target: string;
    schedule_cron: string;
    retention_days: number;
  }) => Promise<void>;
  onDeleteBackup?: (jobId: string, stepUpToken?: string) => Promise<void>;
  onAddLink: (payload: {
    name: string;
    url: string;
    category: string;
    description: string;
  }) => Promise<void>;
  onDeleteLink: (id: string) => Promise<void>;
  onToast: (msg: string) => void;
}) {
  const [linkModal, setLinkModal] = useState(false);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("http://");
  const [category, setCategory] = useState("Siti Web");
  const [description, setDescription] = useState("");
  const [submittingLink, setSubmittingLink] = useState(false);

  const [bkpModal, setBkpModal] = useState(false);
  const [bkpName, setBkpName] = useState("");
  const [bkpStrategy, setBkpStrategy] = useState<"sqlite_platform" | "postgres_docker" | "tar_dir">("sqlite_platform");
  const [bkpTarget, setBkpTarget] = useState("");
  const [bkpCron, setBkpCron] = useState("");
  const [bkpRetention, setBkpRetention] = useState("14");
  const [submittingBkp, setSubmittingBkp] = useState(false);

  const [platformInfo, setPlatformInfo] = useState<PlatformInfo | null>(null);
  const [runningJobId, setRunningJobId] = useState<string | null>(null);
  const [creatingSnap, setCreatingSnap] = useState(false);
  const [confirmRestoreJob, setConfirmRestoreJob] = useState<{ id: string; name: string } | null>(null);
  const [confirmDeleteJob, setConfirmDeleteJob] = useState<{ id: string; name: string } | null>(null);
  const [confirmPlatformSnap, setConfirmPlatformSnap] = useState<string | null>(null);
  const [confirmDeleteLink, setConfirmDeleteLink] = useState<{ id: string; name: string } | null>(null);

  const loadPlatform = useCallback(async () => {
    try {
      const info = await apiFetch<PlatformInfo>("/api/platform/info");
      setPlatformInfo(info);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore info piattaforma");
    }
  }, [onToast]);

  useEffect(() => {
    void loadPlatform();
  }, [loadPlatform]);

  useEffect(() => {
    if (!linkModal && !bkpModal) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setLinkModal(false);
        setBkpModal(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [linkModal, bkpModal]);

  if (!ops) {
    return (
      <div className="glass-panel rounded-[22px] p-8 text-center text-xs text-zinc-400">
        Caricamento stato database e backup...
      </div>
    );
  }

  async function submitLink(e: React.FormEvent) {
    e.preventDefault();
    if (submittingLink) return;
    setSubmittingLink(true);
    try {
      await onAddLink({ name, url, category, description });
      setLinkModal(false);
      setName("");
      setUrl("http://");
      setDescription("");
    } catch {
      // handled by toast in parent
    } finally {
      setSubmittingLink(false);
    }
  }

  async function submitBackupJob(e: React.FormEvent) {
    e.preventDefault();
    if (submittingBkp || !onCreateBackup) return;
    setSubmittingBkp(true);
    const dbType = bkpStrategy === "postgres_docker" ? "postgresql" : bkpStrategy === "tar_dir" ? "files" : "sqlite";
    try {
      await onCreateBackup({
        name: bkpName,
        database_type: dbType,
        strategy: bkpStrategy,
        target: bkpTarget,
        schedule_cron: bkpCron,
        retention_days: Math.max(1, Number(bkpRetention) || 14),
      });
      setBkpModal(false);
      setBkpName("");
      setBkpTarget("");
      setBkpCron("");
    } catch {
      // toast shown in parent
    } finally {
      setSubmittingBkp(false);
    }
  }

  async function handleRun(jobId: string) {
    setRunningJobId(jobId);
    try {
      await onRunBackup(jobId);
    } finally {
      setRunningJobId(null);
    }
  }

  async function handleCreatePlatformSnapshot() {
    if (creatingSnap) return;
    setCreatingSnap(true);
    try {
      const res = await apiFetch<{ name: string }>("/api/platform/snapshot", { method: "POST" });
      onToast(`Snapshot creato: ${res.name}`);
      await loadPlatform();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore snapshot");
    } finally {
      setCreatingSnap(false);
    }
  }

  async function handleRestorePlatformSnapshot(snapName: string, stepUpToken?: string) {
    await apiFetch("/api/platform/restore", {
      method: "POST",
      stepUpToken,
      body: JSON.stringify({ name: snapName }),
    });
    onToast(`Piattaforma ripristinata da ${snapName}`);
    setConfirmPlatformSnap(null);
    await loadPlatform();
  }

  const segmentColor: Record<string, string> = {
    blue: "#38bdf8",
    violet: "#c084fc",
    emerald: "#34d399",
    zinc: "#71717a",
  };

  return (
    <div className="space-y-5">
      {/* Database Health Cards */}
      <section className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
        {ops.databases.map((db) => (
          <div
            key={db.name}
            className="glass-panel glass-panel-interactive rounded-[22px] p-4 flex items-center justify-between gap-3"
          >
            <div className="flex items-center gap-3 min-w-0">
              <GlassOrbIcon accent={db.status === "online" ? "#818cf8" : "#f87171"}>
                <Database className="w-4 h-4" />
              </GlassOrbIcon>
              <div className="min-w-0">
                <div className="text-sm font-semibold tracking-tight truncate">{db.name}</div>
                <div className="text-xs text-zinc-400 font-mono tabular-nums mt-0.5">
                  {db.port ? `:${db.port} · ` : ""}
                  {db.size_label}
                  {db.latency_ms !== null ? ` · ${db.latency_ms} ms` : ""}
                </div>
              </div>
            </div>
            <StatusPill status={db.status} />
          </div>
        ))}
      </section>

      {/* SSD Breakdown */}
      <section className="glass-panel rounded-[22px] p-5 space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold tracking-tight">
            Ripartizione SSD {ops.ssd_breakdown.total_gb.toFixed(0)} GB
          </h2>
          <span className="text-xs font-mono tabular-nums text-zinc-400">
            {ops.ssd_breakdown.used_gb} GB usati · {ops.ssd_breakdown.free_gb} GB liberi
          </span>
        </div>
        <div className="w-full h-3.5 rounded-full glass-inner overflow-hidden flex p-0.5 gap-0.5">
          {ops.ssd_breakdown.segments.map((seg) => (
            <div
              key={seg.label}
              className="h-full first:rounded-l-full last:rounded-r-full"
              style={{
                width: `${((seg.gb / Math.max(1, ops.ssd_breakdown.total_gb)) * 100).toFixed(1)}%`,
                backgroundColor: segmentColor[seg.color] || "#38bdf8",
              }}
              title={`${seg.label}: ${seg.gb} GB`}
            />
          ))}
        </div>
        <div className="flex flex-wrap gap-4 text-xs text-zinc-400 font-mono tabular-nums">
          {ops.ssd_breakdown.segments.map((seg) => (
            <span key={seg.label} className="inline-flex items-center gap-1.5">
              <span
                className="w-2 h-2 rounded-full"
                style={{ backgroundColor: segmentColor[seg.color] || "#38bdf8" }}
              />
              {seg.label}: {seg.gb} GB
            </span>
          ))}
        </div>
      </section>

      {/* Backup & Restore Jobs Table */}
      <section className="glass-panel rounded-[22px] overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/10 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold tracking-tight">Job di Backup & Ripristino</h2>
            <span className="text-xs text-zinc-400">Scheduler APScheduler attivo</span>
          </div>
          {onCreateBackup && (
            <button
              type="button"
              data-testid="new-backup-btn"
              onClick={() => setBkpModal(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full glass-cta text-xs font-medium"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Nuovo Backup</span>
            </button>
          )}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-white/10 text-zinc-400">
                <th className="py-3 px-5 font-medium">Job</th>
                <th className="py-3 px-4 font-medium">Pianificazione</th>
                <th className="py-3 px-4 font-medium">Ultimo Run</th>
                <th className="py-3 px-5 font-medium text-right">Azioni</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {ops.backups.length === 0 ? (
                <tr>
                  <td colSpan={4} className="py-8 text-center text-zinc-500">
                    Nessun job di backup configurato.
                  </td>
                </tr>
              ) : (
                ops.backups.map((b) => (
                  <tr key={b.id}>
                    <td className="py-3.5 px-5">
                      <div className="font-medium">{b.name}</div>
                      <div className="text-xs text-zinc-400">{b.database_type}</div>
                    </td>
                    <td className="py-3.5 px-4 text-zinc-400">{b.schedule}</td>
                    <td className="py-3.5 px-4 font-mono tabular-nums">
                      {b.last_run ? b.last_run.slice(0, 19).replace("T", " ") : "Mai"} · {b.last_size_mb} MB
                    </td>
                    <td className="py-3.5 px-5 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={runningJobId === b.id}
                          onClick={() => void handleRun(b.id)}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill disabled:opacity-50"
                        >
                          <Play className="w-3 h-3" />
                          <span>{runningJobId === b.id ? "In corso..." : "Esegui"}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmRestoreJob({ id: b.id, name: b.name })}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill text-amber-200"
                        >
                          <RotateCcw className="w-3 h-3" />
                          <span>Ripristina</span>
                        </button>
                        {onDeleteBackup && (
                          <button
                            type="button"
                            aria-label={`Elimina backup ${b.name}`}
                            onClick={() => setConfirmDeleteJob({ id: b.id, name: b.name })}
                            className="p-1.5 rounded-full glass-pill text-zinc-400 hover:text-rose-300"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Platform Snapshot & Maintenance */}
      {platformInfo && (
        <section className="glass-panel rounded-[22px] p-5 space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold tracking-tight">
                Snapshot & Ripristino Piattaforma HomeOps Glass
              </h2>
              <p className="text-xs text-zinc-400 font-mono mt-0.5">
                v{platformInfo.version} · commit {platformInfo.git_commit} · DB {platformInfo.db_size_kb} KB
              </p>
            </div>
            <button
              type="button"
              disabled={creatingSnap}
              onClick={() => void handleCreatePlatformSnapshot()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full glass-cta text-xs font-medium disabled:opacity-50"
            >
              <HardDriveDownload className="w-3.5 h-3.5" />
              <span>{creatingSnap ? "Salvataggio..." : "Crea Snapshot Ora"}</span>
            </button>
          </div>
          {platformInfo.snapshots.length > 0 && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
              {platformInfo.snapshots.slice(0, 4).map((s) => (
                <div
                  key={s.name}
                  className="p-3 rounded-2xl glass-inner flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="font-mono truncate">{s.name}</div>
                    <div className="text-zinc-400 font-mono">{s.size_kb} KB</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setConfirmPlatformSnap(s.name)}
                    className="px-3 py-1 rounded-full glass-pill text-amber-200 shrink-0"
                  >
                    Ripristina
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Quick Links */}
      <section className="glass-panel rounded-[22px] p-5 space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold tracking-tight">
            Quick Links (Coolify, Siti Web, API)
          </h2>
          <button
            type="button"
            onClick={() => setLinkModal(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full glass-pill text-xs"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Aggiungi Link</span>
          </button>
        </div>

        {ops.quick_links.length === 0 ? (
          <div className="p-4 rounded-2xl glass-inner text-center text-xs text-zinc-500">
            Nessun Quick Link configurato.
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-3">
            {ops.quick_links.map((l) => {
              const href = safeHref(l.url);
              return (
                <div
                  key={l.id}
                  className="p-3.5 rounded-2xl glass-inner flex items-center justify-between gap-2"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <GlassOrbIcon accent="#38bdf8">
                      <Globe className="w-4 h-4" />
                    </GlassOrbIcon>
                    <div className="min-w-0">
                      <div className="text-xs font-medium truncate">{l.name}</div>
                      <div className="text-xs text-zinc-400 font-mono truncate">{l.url}</div>
                    </div>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    {href && (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label={`Apri ${l.name}`}
                        className="p-1.5 rounded-full glass-pill text-zinc-300"
                      >
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                    <button
                      type="button"
                      aria-label={`Elimina link ${l.name}`}
                      onClick={() => setConfirmDeleteLink({ id: l.id, name: l.name })}
                      className="p-1.5 rounded-full glass-pill text-zinc-400 hover:text-rose-300"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <ConfirmModal
        open={Boolean(confirmRestoreJob)}
        title="Ripristina Backup"
        message={`Vuoi ripristinare l'ultimo archivio per '${confirmRestoreJob?.name}'? Verrà creata una copia di sicurezza prima della sovrascrittura.`}
        confirmLabel="Ripristina Backup"
        requireStepUp
        stepUpAction="backup_restore"
        stepUpResource={confirmRestoreJob?.id || "*"}
        onCancel={() => setConfirmRestoreJob(null)}
        onConfirm={async (tok) => {
          if (confirmRestoreJob) await onRestoreBackup(confirmRestoreJob.id, tok);
          setConfirmRestoreJob(null);
        }}
      />

      <ConfirmModal
        open={Boolean(confirmDeleteJob)}
        title="Elimina Job di Backup"
        message={`Eliminare il job di backup '${confirmDeleteJob?.name}' e la relativa pianificazione?`}
        confirmLabel="Elimina Job"
        requireStepUp
        stepUpAction="backup_delete"
        stepUpResource={confirmDeleteJob?.id || "*"}
        onCancel={() => setConfirmDeleteJob(null)}
        onConfirm={async (tok) => {
          if (confirmDeleteJob && onDeleteBackup) await onDeleteBackup(confirmDeleteJob.id, tok);
          setConfirmDeleteJob(null);
        }}
      />

      <ConfirmModal
        open={Boolean(confirmPlatformSnap)}
        title="Ripristina Snapshot Piattaforma"
        message={`Confermi il ripristino del database dallo snapshot '${confirmPlatformSnap}'?`}
        confirmLabel="Ripristina Snapshot"
        requireStepUp
        stepUpAction="platform_restore"
        stepUpResource="*"
        onCancel={() => setConfirmPlatformSnap(null)}
        onConfirm={(tok) =>
          confirmPlatformSnap ? handleRestorePlatformSnapshot(confirmPlatformSnap, tok) : undefined
        }
      />

      <ConfirmModal
        open={Boolean(confirmDeleteLink)}
        title="Elimina Quick Link"
        message={`Rimuovere '${confirmDeleteLink?.name}' dagli accessi rapidi?`}
        confirmLabel="Elimina Link"
        onCancel={() => setConfirmDeleteLink(null)}
        onConfirm={async () => {
          if (!confirmDeleteLink) return;
          const id = confirmDeleteLink.id;
          setConfirmDeleteLink(null);
          await onDeleteLink(id);
        }}
      />

      {linkModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Nuovo Quick Link"
        >
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setLinkModal(false)} />
          <form
            onSubmit={submitLink}
            className="relative z-10 w-full max-w-sm rounded-[26px] glass-modal p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Nuovo Quick Link</h3>
              <button
                type="button"
                aria-label="Chiudi modale link"
                onClick={() => setLinkModal(false)}
                className="p-1.5 rounded-full glass-pill"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <input
                required
                placeholder="Nome (es. Grafana Server)"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              />
              <input
                required
                placeholder="URL (https://...)"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
              />
              <select
                aria-label="Categoria Quick Link"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              >
                <option value="Coolify" className="bg-zinc-900">Coolify</option>
                <option value="Siti Web" className="bg-zinc-900">Siti Web</option>
                <option value="API" className="bg-zinc-900">API</option>
                <option value="Database" className="bg-zinc-900">Database</option>
                <option value="Altro" className="bg-zinc-900">Altro</option>
              </select>
              <input
                placeholder="Descrizione opzionale"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={submittingLink}
              className="w-full py-2.5 rounded-full glass-cta text-xs font-medium disabled:opacity-50"
            >
              {submittingLink ? "Salvataggio..." : "Aggiungi Link"}
            </button>
          </form>
        </div>
      )}

      {bkpModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Nuovo Job di Backup"
        >
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setBkpModal(false)} />
          <form
            onSubmit={submitBackupJob}
            className="relative z-10 w-full max-w-sm rounded-[26px] glass-modal p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Nuovo Job di Backup</h3>
              <button
                type="button"
                aria-label="Chiudi modale backup"
                onClick={() => setBkpModal(false)}
                className="p-1.5 rounded-full glass-pill"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <input
                required
                minLength={2}
                placeholder="Nome job (es. Backup Progetti Notturno)"
                value={bkpName}
                onChange={(e) => setBkpName(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              />
              <select
                aria-label="Strategia Backup"
                value={bkpStrategy}
                onChange={(e) =>
                  setBkpStrategy(e.target.value as "sqlite_platform" | "postgres_docker" | "tar_dir")
                }
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              >
                <option value="sqlite_platform" className="bg-zinc-900">SQLite Piattaforma (Hot Backup)</option>
                <option value="tar_dir" className="bg-zinc-900">Archivio Cartella Progetti (tar.gz)</option>
                <option value="postgres_docker" className="bg-zinc-900">PostgreSQL Container (pg_dumpall)</option>
              </select>
              {bkpStrategy === "postgres_docker" && (
                <input
                  placeholder="Nome container Postgres (es. postgres-main)"
                  value={bkpTarget}
                  onChange={(e) => setBkpTarget(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
                />
              )}
              <input
                placeholder="Cron opzionale (es. 0 3 * * * per 03:00)"
                value={bkpCron}
                onChange={(e) => setBkpCron(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
              />
              <input
                type="number"
                min={1}
                max={365}
                placeholder="Retention giorni (14)"
                value={bkpRetention}
                onChange={(e) => setBkpRetention(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={submittingBkp}
              className="w-full py-2.5 rounded-full glass-cta text-xs font-medium disabled:opacity-50"
            >
              {submittingBkp ? "Creazione..." : "Crea Job Backup"}
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
