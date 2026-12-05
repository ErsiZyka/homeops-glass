import { useEffect, useState } from "react";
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
  X,
} from "lucide-react";
import { apiFetch } from "../lib/api";
import { GlassOrbIcon, StatusPill } from "../components/GlassPrimitives";
import type { AgentKitInfo, CoolifyResource, ManagedProject } from "../types";

export function CoolifyProjectsPage({
  onToast,
}: {
  onToast: (msg: string) => void;
}) {
  const [resources, setResources] = useState<CoolifyResource[]>([]);
  const [coolifyConnected, setCoolifyConnected] = useState(false);
  const [coolifyEndpoint, setCoolifyEndpoint] = useState("");
  const [tokenConfigured, setTokenConfigured] = useState(false);
  const [projects, setProjects] = useState<ManagedProject[]>([]);
  const [kitOpen, setKitOpen] = useState(false);
  const [kitInfo, setKitInfo] = useState<AgentKitInfo | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  async function loadAll() {
    const [coolData, projData] = await Promise.all([
      apiFetch<{
        connected: boolean;
        endpoint: string;
        token_configured: boolean;
        resources: CoolifyResource[];
      }>("/api/coolify/overview"),
      apiFetch<{ projects: ManagedProject[] }>("/api/projects"),
    ]);
    setResources(coolData.resources);
    setCoolifyConnected(coolData.connected);
    setCoolifyEndpoint(coolData.endpoint);
    setTokenConfigured(coolData.token_configured);
    setProjects(projData.projects);
  }

  useEffect(() => {
    loadAll().catch(() => {});
  }, []);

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
                  coolifyConnected
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-sky-500/15 text-sky-300"
                }`}
              >
                {coolifyConnected
                  ? "API Connessa"
                  : tokenConfigured
                    ? "Endpoint non raggiungibile"
                    : "Preview (imposta COOLIFY_API_TOKEN)"}
              </span>
            </div>
            <div className="text-xs text-zinc-400 font-mono truncate mt-0.5">
              Endpoint: {coolifyEndpoint || "http://host.docker.internal:8000"}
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

      {/* Coolify Apps & Services Table */}
      <section className="glass-panel rounded-[22px] overflow-x-auto">
        <div className="px-5 py-3.5 border-b border-white/10 flex items-center justify-between">
          <h2 className="text-sm font-semibold tracking-tight">Applicazioni & Servizi Coolify</h2>
          <span className="text-xs font-mono text-zinc-400">{resources.length} risorse</span>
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
            {resources.map((r) => {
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
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      {/* Managed Projects Registered by Agents */}
      <section className="space-y-3">
        <div className="flex items-center justify-between px-1">
          <div>
            <h2 className="text-sm font-semibold tracking-tight">
              Progetti Trasferiti & Registrati sul Server
            </h2>
            <p className="text-xs text-zinc-400">
              Ogni progetto inviato da un Agente AI tramite <code className="font-mono">/api/agent/register</code> compare qui automaticamente.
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
                      <h3 className="text-sm font-semibold truncate">{p.name}</h3>
                      <div className="text-xs text-zinc-400 font-mono truncate">
                        {p.runtime} · {p.type}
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

              <div className="pt-3 border-t border-white/10 flex items-center justify-between text-xs">
                <span className="text-zinc-500 font-mono">by {p.deployed_by}</span>
                <div className="flex items-center gap-1.5">
                  {p.url && (
                    <a
                      href={p.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                    >
                      <span>Apri</span>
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

      {/* Agent Auto-Deploy Kit Modal */}
      {kitOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-md"
            onClick={() => setKitOpen(false)}
          />
          <div className="relative z-10 w-full max-w-2xl rounded-[26px] glass-modal p-6 space-y-5 max-h-[90vh] overflow-y-auto">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold tracking-tight">
                  Kit Auto-Deploy per Agenti AI
                </h3>
                <p className="text-xs text-zinc-400 mt-0.5">
                  Dai questo prompt al tuo agente quando vuoi trasferire un nuovo progetto o bot sul Mini PC MI9.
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
                    <span className="font-medium text-zinc-200">
                      1. Prompt pronto per il tuo Agente
                    </span>
                    <button
                      onClick={() => copyText("prompt", kitInfo.agent_prompt)}
                      className="inline-flex items-center gap-1 px-3 py-1 rounded-full glass-pill"
                    >
                      {copiedKey === "prompt" ? (
                        <Check className="w-3 h-3 text-emerald-400" />
                      ) : (
                        <Copy className="w-3 h-3" />
                      )}
                      <span>Copia prompt</span>
                    </button>
                  </div>
                  <div className="p-3.5 rounded-2xl glass-inner font-mono leading-relaxed text-zinc-300">
                    {kitInfo.agent_prompt}
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-zinc-200">
                      2. Manifest <code className="font-mono">mi9.project.json</code>
                    </span>
                    <button
                      onClick={() =>
                        copyText("manifest", JSON.stringify(kitInfo.manifest_example, null, 2))
                      }
                      className="inline-flex items-center gap-1 px-3 py-1 rounded-full glass-pill"
                    >
                      {copiedKey === "manifest" ? (
                        <Check className="w-3 h-3 text-emerald-400" />
                      ) : (
                        <Copy className="w-3 h-3" />
                      )}
                      <span>Copia JSON</span>
                    </button>
                  </div>
                  <pre className="p-3.5 rounded-2xl glass-inner font-mono text-zinc-300 overflow-x-auto">
                    {JSON.stringify(kitInfo.manifest_example, null, 2)}
                  </pre>
                </div>

                <div className="p-3.5 rounded-2xl glass-inner space-y-1 text-zinc-400">
                  <div>
                    Endpoint registrazione:{" "}
                    <code className="font-mono text-zinc-200">{kitInfo.register_endpoint}</code>
                  </div>
                  <div>
                    Header sicurezza:{" "}
                    <code className="font-mono text-zinc-200">{kitInfo.header_name}</code> (definito
                    in <code className="font-mono">.env</code> come{" "}
                    <code className="font-mono">AGENT_API_KEY</code>)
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
