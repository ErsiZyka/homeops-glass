import React, { useCallback, useEffect, useRef, useState } from "react";
import { KeyRound, ShieldCheck, Trash2, Copy, Check, Plus, FileCode, RefreshCw } from "lucide-react";
import { apiFetch, copyToClipboard } from "../lib/api";
import { GlassOrbIcon } from "../components/GlassPrimitives";
import { ConfirmModal } from "../components/ConfirmModal";
import type { AgentTokenMeta, AuditLogEntry } from "../types";

export function SecurityAgentsPage({ onToast }: { onToast: (msg: string) => void }) {
  const [scopes, setScopes] = useState<string[]>([]);
  const [tokens, setTokens] = useState<AgentTokenMeta[]>([]);
  const [audits, setAudits] = useState<AuditLogEntry[]>([]);

  const [tokName, setTokName] = useState("");
  const [selectedScopes, setSelectedScopes] = useState<string[]>([
    "server:read",
    "files:write",
    "env:write",
    "projects:read",
    "projects:deploy",
    "projects:rollback",
    "logs:read",
  ]);
  const [revealedToken, setRevealedToken] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [formError, setFormError] = useState("");
  const [revokeTarget, setRevokeTarget] = useState<AgentTokenMeta | null>(null);

  const [auditActor, setAuditActor] = useState("");
  const [auditAction, setAuditAction] = useState("");
  const [mcpTab, setMcpTab] = useState<"codex" | "opencode" | "pi" | "cli">("codex");
  const copyTimerRef = useRef<number | null>(null);

  const loadAll = useCallback(
    async (actorFilter = auditActor, actionFilter = auditAction) => {
      try {
        const params = new URLSearchParams({ limit: "60" });
        if (actorFilter.trim()) params.set("actor", actorFilter.trim());
        if (actionFilter.trim()) params.set("action", actionFilter.trim());
        const [scRes, tokRes, audRes] = await Promise.all([
          apiFetch<{ scopes: string[] }>("/api/security/scopes"),
          apiFetch<{ tokens: AgentTokenMeta[] }>("/api/security/tokens"),
          apiFetch<{ logs: AuditLogEntry[] }>(`/api/security/audit?${params.toString()}`),
        ]);
        setScopes(scRes.scopes);
        setTokens(tokRes.tokens);
        setAudits(audRes.logs);
      } catch (err) {
        onToast(err instanceof Error ? err.message : "Errore caricamento sicurezza/audit");
      }
    },
    [auditActor, auditAction, onToast]
  );

  useEffect(() => {
    void loadAll("", "");
    return () => {
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  function toggleScope(sc: string) {
    setFormError("");
    setSelectedScopes((prev) =>
      prev.includes(sc) ? prev.filter((x) => x !== sc) : [...prev, sc]
    );
  }

  async function handleCreateToken(e: React.FormEvent) {
    e.preventDefault();
    setFormError("");
    if (tokName.trim().length < 2) {
      setFormError("Inserisci un nome agente di almeno 2 caratteri.");
      return;
    }
    if (selectedScopes.length === 0) {
      setFormError("Seleziona almeno uno scope per il token.");
      return;
    }
    try {
      const res = await apiFetch<{ token: string; meta: AgentTokenMeta }>(
        "/api/security/tokens",
        {
          method: "POST",
          body: JSON.stringify({ name: tokName.trim(), scopes: selectedScopes }),
        }
      );
      setRevealedToken(res.token);
      setTokName("");
      onToast(`Token '${res.meta.name}' creato`);
      await loadAll();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore creazione token");
    }
  }

  async function confirmRevoke(id: string, stepUpToken?: string) {
    await apiFetch(`/api/security/tokens/${encodeURIComponent(id)}`, {
      method: "DELETE",
      stepUpToken,
    });
    onToast("Token revocato");
    setRevokeTarget(null);
    await loadAll();
  }

  const origin = typeof window !== "undefined" ? window.location.origin : "http://IP-SERVER:8088";
  const tokenPreview = revealedToken || "SOSTITUISCI_CON_TOKEN_GENERATO";

  const mcpSnippets: Record<typeof mcpTab, string> = {
    codex: `[mcp_servers.mi9_control]\ncommand = "/opt/mi9-control/backend/.venv/bin/python"\nargs = ["/opt/mi9-control/mcp_server/mi9_mcp_server.py"]\n\n[mcp_servers.mi9_control.env]\nMI9_URL = "${origin}"\nMI9_API_KEY = "${tokenPreview}"`,
    opencode: JSON.stringify(
      {
        mcp: {
          "mi9-control": {
            type: "local",
            command: [
              "/opt/mi9-control/backend/.venv/bin/python",
              "/opt/mi9-control/mcp_server/mi9_mcp_server.py",
            ],
            environment: { MI9_URL: origin, MI9_API_KEY: tokenPreview },
            enabled: true,
          },
        },
      },
      null,
      2
    ),
    pi: JSON.stringify(
      {
        mcpServers: {
          "mi9-control": {
            command: "/opt/mi9-control/backend/.venv/bin/python",
            args: ["/opt/mi9-control/mcp_server/mi9_mcp_server.py"],
            env: { MI9_URL: origin, MI9_API_KEY: tokenPreview },
          },
        },
      },
      null,
      2
    ),
    cli: `export MI9_URL="${origin}"\nexport MI9_API_KEY="${tokenPreview}"\npython3 cli/mi9ctl.py profile\npython3 cli/mi9ctl.py doctor\npython3 cli/mi9ctl.py push ./mio-progetto --slug mio-progetto --mem-mb 512`,
  };

  async function copySnippet(id: string, text: string) {
    const ok = await copyToClipboard(text);
    if (!ok) {
      onToast("Copia negli appunti non riuscita");
      return;
    }
    setCopiedId(id);
    onToast("Copiato negli appunti");
    if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => setCopiedId(null), 1500);
  }

  return (
    <div className="space-y-5">
      {/* Revealed One-Time Token Alert */}
      {revealedToken && (
        <div
          data-testid="revealed-token-banner"
          className="glass-panel rounded-[22px] p-4 border border-emerald-400/40 bg-emerald-500/10 flex flex-wrap items-center justify-between gap-3 text-xs"
        >
          <div className="space-y-1 min-w-0">
            <div className="font-semibold text-emerald-300">
              Copia subito il token agente (mostrato una sola volta):
            </div>
            <div className="font-mono text-zinc-100 select-all break-all">{revealedToken}</div>
          </div>
          <button
            type="button"
            onClick={() => void copySnippet("revealed", revealedToken)}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full glass-cta font-medium"
          >
            {copiedId === "revealed" ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
            <span>Copia Token</span>
          </button>
        </div>
      )}

      {/* Scoped Tokens Builder & List */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <form onSubmit={handleCreateToken} className="glass-panel rounded-[22px] p-5 space-y-4">
          <div className="flex items-center gap-3">
            <GlassOrbIcon accent="#38bdf8">
              <KeyRound className="w-4 h-4" />
            </GlassOrbIcon>
            <div>
              <h2 className="text-sm font-semibold tracking-tight">
                Nuovo Token Agente AI (Scope Granulari)
              </h2>
              <p className="text-xs text-zinc-400">
                Principio del minimo privilegio · Revocabile in qualsiasi momento
              </p>
            </div>
          </div>

          <input
            required
            minLength={2}
            placeholder="Nome agente (es. Codex, OpenCode, DeepSeek)"
            value={tokName}
            onChange={(e) => {
              setTokName(e.target.value);
              setFormError("");
            }}
            className="w-full px-3.5 py-2.5 text-xs rounded-2xl glass-inner text-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs">
            {scopes.map((sc) => (
              <label
                key={sc}
                className="flex items-center gap-2 p-2 rounded-xl glass-inner cursor-pointer font-mono"
              >
                <input
                  type="checkbox"
                  checked={selectedScopes.includes(sc)}
                  onChange={() => toggleScope(sc)}
                  className="accent-sky-400"
                />
                <span className="truncate">{sc}</span>
              </label>
            ))}
          </div>

          {formError && (
            <div className="text-xs text-rose-300 bg-rose-500/15 border border-rose-400/30 rounded-xl px-3 py-2">
              {formError}
            </div>
          )}

          <button
            type="submit"
            disabled={selectedScopes.length === 0}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full glass-cta text-xs font-medium disabled:opacity-50"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Genera Token Revocabile</span>
          </button>
        </form>

        <div className="glass-panel rounded-[22px] p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold tracking-tight">Token Emessi</h2>
            <span className="text-xs font-mono text-zinc-400">{tokens.length} token</span>
          </div>
          <div className="space-y-2 max-h-72 overflow-y-auto">
            {tokens.length === 0 ? (
              <div className="p-4 rounded-2xl glass-inner text-xs text-zinc-400">
                Nessun token agente emesso. Crea un token per collegare Codex, OpenCode o PI Code Agent.
              </div>
            ) : (
              tokens.map((t) => (
                <div
                  key={t.id}
                  data-testid={`token-row-${t.name}`}
                  className="p-3 rounded-2xl glass-inner flex items-center justify-between gap-2 text-xs"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold">{t.name}</span>
                      <span className="font-mono text-zinc-400">{t.prefix}…</span>
                      {t.revoked && (
                        <span className="px-2 py-0.5 rounded-full bg-rose-500/20 text-rose-300 text-[11px]">
                          Revocato
                        </span>
                      )}
                    </div>
                    <div className="font-mono text-[11px] text-zinc-400 truncate">
                      {t.scopes.join(", ")}
                    </div>
                  </div>
                  {!t.revoked && (
                    <button
                      type="button"
                      onClick={() => setRevokeTarget(t)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill text-rose-200 shrink-0"
                    >
                      <Trash2 className="w-3 h-3" />
                      <span>Revoca</span>
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </section>

      {/* Ready-to-Use MCP Configs */}
      <section className="glass-panel rounded-[22px] p-5 space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <FileCode className="w-4 h-4 text-sky-400" />
            <h2 className="text-sm font-semibold tracking-tight">
              Configurazioni MCP & CLI pronte per i tuoi Agenti
            </h2>
          </div>
          <div className="inline-flex flex-wrap max-w-full rounded-full glass-inner p-1 text-xs">
            {(
              [
                ["codex", "Codex TOML"],
                ["opencode", "OpenCode"],
                ["pi", "PI / DeepSeek / MCP"],
                ["cli", "CLI mi9ctl"],
              ] as const
            ).map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                onClick={() => setMcpTab(k)}
                className={`px-3 py-1 rounded-full ${
                  mcpTab === k ? "glass-pill text-white" : "text-zinc-400"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>

        <div className="relative">
          <pre className="p-4 rounded-2xl glass-inner font-mono text-xs text-zinc-200 overflow-x-auto">
            {mcpSnippets[mcpTab]}
          </pre>
          <button
            type="button"
            onClick={() => void copySnippet("snippet", mcpSnippets[mcpTab])}
            className="absolute top-3 right-3 inline-flex items-center gap-1 px-3 py-1 rounded-full glass-pill text-xs"
          >
            {copiedId === "snippet" ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
            <span>Copia</span>
          </button>
        </div>
      </section>

      {/* Audit Log Table */}
      <section className="glass-panel rounded-[22px] overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/10 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
            <h2 className="text-sm font-semibold tracking-tight">
              Audit Log Operazioni (Admin & Agenti AI)
            </h2>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <input
              type="text"
              placeholder="Attore..."
              value={auditActor}
              onChange={(e) => setAuditActor(e.target.value)}
              className="px-3 py-1.5 rounded-full glass-inner font-mono text-zinc-100 w-28 sm:w-36 focus:outline-none"
            />
            <input
              type="text"
              placeholder="Azione..."
              value={auditAction}
              onChange={(e) => setAuditAction(e.target.value)}
              className="px-3 py-1.5 rounded-full glass-inner font-mono text-zinc-100 w-28 sm:w-36 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => void loadAll(auditActor, auditAction)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill"
            >
              <RefreshCw className="w-3 h-3" />
              <span>Filtra</span>
            </button>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-white/10 text-zinc-400">
                <th className="py-2.5 px-5 font-medium">Timestamp</th>
                <th className="py-2.5 px-4 font-medium">Attore</th>
                <th className="py-2.5 px-4 font-medium">Azione</th>
                <th className="py-2.5 px-4 font-medium">Risorsa</th>
                <th className="py-2.5 px-5 font-medium">Esito</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {audits.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-zinc-500">
                    Nessuna operazione trovata nell'Audit Log.
                  </td>
                </tr>
              ) : (
                audits.map((a) => (
                  <tr key={a.id} className="hover:bg-white/[0.03]">
                    <td className="py-2.5 px-5 font-mono text-zinc-400">
                      {a.timestamp.replace("T", " ")}
                    </td>
                    <td className="py-2.5 px-4 font-mono">
                      {a.actor} <span className="text-zinc-500">({a.actor_type})</span>
                    </td>
                    <td className="py-2.5 px-4 font-mono text-sky-300">{a.action}</td>
                    <td className="py-2.5 px-4 font-mono truncate max-w-xs">{a.resource}</td>
                    <td className="py-2.5 px-5 font-mono">
                      <span
                        className={
                          a.status === "ok"
                            ? "text-emerald-300"
                            : a.status === "denied" || a.status === "failed"
                              ? "text-rose-300"
                              : "text-amber-300"
                        }
                      >
                        {a.status}
                      </span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      <ConfirmModal
        open={Boolean(revokeTarget)}
        title="Revoca Token Agente"
        message={`Confermi la revoca definitiva del token '${revokeTarget?.name}' (${revokeTarget?.prefix}…)? Gli agenti che lo usano perderanno subito l'accesso.`}
        confirmLabel="Revoca Token"
        requireStepUp
        stepUpAction="token_revoke"
        stepUpResource={revokeTarget?.id || "*"}
        onCancel={() => setRevokeTarget(null)}
        onConfirm={(tok) => (revokeTarget ? confirmRevoke(revokeTarget.id, tok) : undefined)}
      />
    </div>
  );
}
