import React, { useState } from "react";
import { Lock, Shield, ArrowRight } from "lucide-react";
import { apiFetch } from "../lib/api";
import type { AuthSession } from "../types";

export function LoginPage({ onSuccess }: { onSuccess: (session: AuthSession) => void }) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const session = await apiFetch<AuthSession>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      onSuccess(session);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Errore di accesso");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="relative min-h-screen flex items-center justify-center p-4 overflow-hidden">
      <div className="relative z-10 w-full max-w-sm rounded-[28px] glass-modal p-7 space-y-6">
        <div className="flex items-center gap-3.5">
          <div
            className="w-11 h-11 rounded-2xl flex items-center justify-center font-mono text-sm font-semibold border border-white/25"
            style={{
              background:
                "linear-gradient(145deg, rgba(56,189,248,0.42), rgba(167,139,250,0.28))",
              boxShadow: "inset 0 1px 0 rgba(255,255,255,0.35)",
            }}
          >
            HG
          </div>
          <div>
            <h1 className="text-base font-semibold tracking-tight">HomeOps Glass</h1>
            <p className="text-xs text-zinc-400">Ubuntu Server · Self-Hosted Control Panel</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="login-username" className="block text-xs text-zinc-400">Username</label>
            <input
              id="login-username"
              type="text"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
              autoFocus
              className="w-full px-3.5 py-2.5 text-xs rounded-2xl glass-inner text-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor="login-password" className="block text-xs text-zinc-400">Password</label>
            <input
              id="login-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Password dal file .env"
              required
              className="w-full px-3.5 py-2.5 text-xs rounded-2xl glass-inner text-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
            />
          </div>

          {error && (
            <div data-testid="login-error" className="px-3 py-2 rounded-xl bg-rose-500/15 border border-rose-400/30 text-xs text-rose-200">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 px-4 rounded-full glass-cta text-xs font-semibold flex items-center justify-center gap-2 disabled:opacity-60"
          >
            <Lock className="w-3.5 h-3.5" />
            <span>{loading ? "Verifica in corso..." : "Sblocca Server"}</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </form>

        <div className="pt-3 border-t border-white/10 flex items-center gap-2 text-xs text-zinc-400">
          <Shield className="w-3.5 h-3.5 shrink-0 text-sky-400" />
          <span>
            Credenziali configurate via <code className="font-mono text-zinc-200">.env</code>
          </span>
        </div>
      </div>
    </div>
  );
}
