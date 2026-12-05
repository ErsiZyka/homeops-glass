import React, { useEffect, useState } from "react";
import { KeyRound, ShieldCheck, Trash2, Copy, Check, Plus, FileCode } from "lucide-react";
import { apiFetch } from "../lib/api";
import { GlassOrbIcon } from "../components/GlassPrimitives";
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
  const [copied, setCopied] = useState(false);

  const [mcpTab, setMcpTab] = useState<"codex" | "opencode" | "pi" | "cli">("codex");

  async function loadAll() {
    const [scRes, tokRes, audRes] = await Promise.all([
      apiFetch<{ scopes: string[] }>("/api/security/scopes"),
      apiFetch<{ tokens: AgentTokenMeta[] }>("/api/security/tokens"),
      apiFetch<{ logs: AuditLogEntry[] }>("/api/security/audit?limit=50"),
    ]);
    setScopes(scRes.scopes);
    setTokens(tokRes.tokens);
    setAudits(audRes.logs);
  }

  useEffect(() => {
    loadAll().catch(() => {});
  }, []);

  function toggleScope(sc: string) {
    setSelectedScopes((prev) =>
      prev.includes(sc) ? prev.filter((x) => x !== sc) : [...prev, sc]
    );
  }

  async function handleCreateToken(e: React.FormEvent) {
    e.preventDefault();
    if (!tokName.trim() || selectedScopes.length === 0) return;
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

  async function handleRevoke(id: string) {
    try {
      await apiFetch(`/api/security/tokens/${id}`, { method: "DELETE" });
      onToast("Token revocato");
      await loadAll();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore revoca token");
    }
  }

  const origin = typeof window !== "undefined" ? window.location.origin : "http://IP-MI9:8088";
  const tokenPreview = revealedToken || "SOSTITUISCI_CON_TOKEN_GENERATO";

  const mcpSnippets: Record<typeof mcpTab, string> = {
    codex: `[mcp_servers.mi9_control]\ncommand = "python3"\nargs = ["/srv/projects/dashboard-server/mcp_server/mi9_mcp_server.py"]\n\n[mcp_servers.mi9_control.env]\nMI9_URL = "${origin}"\nMI9_API_KEY = "${tokenPreview}"`,
    opencode: JSON.stringify(
      {
        mcp: {
          "mi9-control": {
            type: "local",
            command: ["python3", "/srv/projects/dashboard-server/mcp_server/mi9_mcp_server.py"],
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
            command: "python3",
            args: ["/srv/projects/dashboard-server/mcp_server/mi9_mcp_server.py"],
            env: { MI9_URL: origin, MI9_API_KEY: tokenPreview },
          },
        },
      },
      null,
      2
    ),
    cli: `export MI9_URL="${origin}"\nexport MI9_API_KEY="${tokenPreview}"\npython3 cli/mi9ctl.py profile\npython3 cli/mi9ctl.py push ./mio-progetto --slug mio-progetto --mem-mb 512`,
  };

  function copySnippet(text: string) {
    navigator.clipboard?.writeText(text);
    setCopied(true);
    onToast("Copiato negli appunti");
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div className="space-y-5">
      {/* Revealed One-Time Token Alert */}
      {revealedToken && (
        <div className="glass-panel rounded-[22px] p-4 border border-emerald-400/40 bg-emerald-500/10 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="space-y-1">
            <div className="font-semibold text-emerald-300">
              Copia subito il token agente (mostrato una sola volta):
            </div>
            <div className="font-mono text-zinc-100 select-all break-all">{revealedToken}</div>
          </div>
          <button
            onClick={() => copySnippet(revealedToken)}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full glass-cta font-medium"
          >
            {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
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
            placeholder="Nome agente (es. Codex, OpenCode, DeepSeek)"
            value={tokName}
            onChange={(e) => setTokName(e.target.value)}
            className="w-full px-3.5 py-2.5 text-xs rounded-2xl glass-inner text-zinc-100 focus:outline-none"
          />

          <div className="grid grid-cols-2 gap-1.5 text-xs">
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

          <button
            type="submit"
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full glass-cta text-xs font-medium"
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
                      onClick={() => handleRevoke(t.id)}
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
          <div className="inline-flex rounded-full glass-inner p-1 text-xs">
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
            onClick={() => copySnippet(mcpSnippets[mcpTab])}
            className="absolute top-3 right-3 inline-flex items-center gap-1 px-3 py-1 rounded-full glass-pill text-xs"
          >
            {copied ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
            <span>Copia</span>
          </button>
        </div>
      </section>

      {/* Audit Log Table */}
      <section className="glass-panel rounded-[22px] overflow-x-auto">
        <div className="px-5 py-3.5 border-b border-white/10 flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-emerald-400" />
          <h2 className="text-sm font-semibold tracking-tight">
            Audit Log Operazioni (Admin & Agenti AI)
          </h2>
        </div>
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
            {audits.map((a) => (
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
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
