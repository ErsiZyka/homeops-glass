import React, { useState } from "react";
import {
  LayoutGrid,
  Rocket,
  Box,
  Bot,
  Terminal,
  Sparkles,
  Database,
  Cpu,
  Search,
  Clock,
  LogOut,
  SlidersHorizontal,
  AlertTriangle,
} from "lucide-react";
import type { AuthSession, TabId } from "../types";
import { formatUptime } from "../lib/api";

const NAV_ITEMS: { id: TabId; label: string; short: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: "overview", label: "Panoramica", short: "Home", icon: LayoutGrid },
  { id: "coolify", label: "Coolify & Progetti", short: "Coolify", icon: Rocket },
  { id: "docker", label: "Docker", short: "Docker", icon: Box },
  { id: "workloads", label: "Bot & Script", short: "Bot", icon: Bot },
  { id: "terminal", label: "Terminale", short: "Shell", icon: Terminal },
  { id: "ai", label: "AI Locale", short: "AI", icon: Sparkles },
  { id: "ops", label: "Database & Backup", short: "Backup", icon: Database },
  { id: "hardware", label: "Hardware MI9", short: "MI9", icon: Cpu },
];

export function Layout({
  activeTab,
  onSelectTab,
  session,
  uptimeSeconds,
  onOpenCmd,
  onLogout,
  children,
}: {
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
  session: AuthSession;
  uptimeSeconds: number;
  onOpenCmd: () => void;
  onLogout: () => void;
  children: React.ReactNode;
}) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const currentTitle = NAV_ITEMS.find((n) => n.id === activeTab)?.label ?? "Panoramica";

  return (
    <div className="relative min-h-screen flex flex-col md:flex-row">
      {/* Mobile Header */}
      <header className="md:hidden sticky top-2 mx-3 mt-2 z-30 glass-topbar rounded-2xl flex items-center justify-between px-4 py-2.5">
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 rounded-full glass-inner flex items-center justify-center font-mono text-xs font-semibold">
            M9
          </div>
          <span className="font-semibold text-sm tracking-tight">MI9 Control</span>
        </div>
        <div className="flex items-center gap-1.5">
          <button onClick={onOpenCmd} className="glass-pill p-2 rounded-full text-zinc-300">
            <Search className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => setMobileMenuOpen((v) => !v)}
            className="glass-pill p-2 rounded-full text-zinc-300"
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
          </button>
        </div>
      </header>

      {/* Floating Apple Glass Sidebar */}
      <aside
        className={`${
          mobileMenuOpen ? "flex" : "hidden"
        } md:flex md:w-64 md:shrink-0 md:m-3.5 md:rounded-[24px] glass-sidebar flex-col justify-between p-4 md:sticky md:top-3.5 md:h-[calc(100vh-1.75rem)] z-20`}
      >
        <div className="space-y-6">
          <div className="hidden md:flex items-center gap-3 px-2 pt-1">
            <div
              className="w-9 h-9 rounded-2xl flex items-center justify-center font-mono text-xs font-semibold border border-white/20"
              style={{
                background:
                  "linear-gradient(145deg, rgba(56,189,248,0.42), rgba(167,139,250,0.26))",
                boxShadow: "inset 0 1px 0 rgba(255,255,255,0.32)",
              }}
            >
              M9
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight leading-none">
                {session.server_name}
              </div>
              <div className="text-xs text-zinc-400 mt-1.5 flex items-center gap-1.5">
                <span className="relative flex h-2 w-2">
                  <span className="beacon-ring absolute inline-flex h-full w-full rounded-full bg-emerald-400" />
                  <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-400" />
                </span>
                <span>Ubuntu Server</span>
              </div>
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="px-3 text-xs font-medium text-zinc-400 tracking-wide">
              Piattaforma
            </div>
            <nav className="space-y-1">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                const active = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    onClick={() => {
                      onSelectTab(item.id);
                      setMobileMenuOpen(false);
                    }}
                    className={`w-full flex items-center justify-between px-3 py-2.5 rounded-2xl text-xs font-medium border transition-all ${
                      active
                        ? "glass-nav-active text-white"
                        : "border-transparent text-zinc-400 hover:text-zinc-100 hover:bg-white/5"
                    }`}
                  >
                    <span className="inline-flex items-center gap-2.5">
                      <Icon className={`w-4 h-4 ${active ? "text-sky-400" : "text-zinc-400"}`} />
                      <span>{item.label}</span>
                    </span>
                    {active && <span className="w-1.5 h-1.5 rounded-full bg-sky-400" />}
                  </button>
                );
              })}
            </nav>
          </div>
        </div>

        <div className="space-y-2.5 pt-4 border-t border-white/10">
          <div className="glass-inner rounded-2xl p-3.5 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold tracking-tight">Ryzen 5 7640HS</span>
              <span className="text-xs px-2 py-0.5 rounded-full font-mono bg-emerald-500/15 text-emerald-300">
                24/7
              </span>
            </div>
            <div className="text-xs text-zinc-400 font-mono tabular-nums">
              Zen 4 · 6C/12T · 16 GB
            </div>
            <div className="flex items-center justify-between text-xs text-zinc-400 pt-1.5 border-t border-white/10">
              <span>Radeon 760M</span>
              <span className="font-mono">8 CU · RDNA 3</span>
            </div>
          </div>

          <button
            onClick={onLogout}
            className="w-full px-3.5 py-2 rounded-2xl glass-pill text-xs flex items-center justify-between text-zinc-300"
          >
            <span className="inline-flex items-center gap-2">
              <LogOut className="w-3.5 h-3.5 text-zinc-400" />
              <span>Esci ({session.username})</span>
            </span>
          </button>
        </div>
      </aside>

      {/* Mobile Nav Strip */}
      <div className="md:hidden flex items-center gap-1.5 overflow-x-auto whitespace-nowrap px-4 py-2.5">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onSelectTab(item.id)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full text-xs font-medium border ${
                active ? "glass-nav-active text-white" : "glass-pill text-zinc-400"
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{item.short}</span>
            </button>
          );
        })}
      </div>

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="sticky top-3.5 z-20 mx-4 md:mx-5 mt-3.5 glass-topbar rounded-2xl px-4 md:px-5 py-2.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="text-xs font-mono text-zinc-400">mi9</span>
            <span className="text-zinc-500">/</span>
            <h1 className="text-sm font-semibold tracking-tight truncate">{currentTitle}</h1>
            <span
              className={`text-xs px-2.5 py-0.5 rounded-full glass-inner ${
                session.mode === "live" ? "text-emerald-300" : "text-sky-300"
              }`}
            >
              {session.mode === "live" ? "Live" : "Preview"}
            </span>
            {session.default_password_warning && (
              <span
                title="Cambia ADMIN_PASSWORD nel file .env prima di esporre su Internet"
                className="hidden sm:inline-flex items-center gap-1 text-xs px-2.5 py-0.5 rounded-full bg-amber-500/15 border border-amber-400/30 text-amber-200"
              >
                <AlertTriangle className="w-3 h-3" />
                <span>Password default</span>
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 text-xs">
            <button
              onClick={onOpenCmd}
              className="hidden sm:inline-flex items-center gap-3 px-3.5 py-1.5 rounded-full glass-pill text-zinc-400"
            >
              <span className="inline-flex items-center gap-1.5">
                <Search className="w-3.5 h-3.5" />
                <span>Cerca o azione...</span>
              </span>
              <kbd className="px-1.5 py-0.5 rounded-full glass-inner font-mono text-xs text-zinc-200">
                ⌘K
              </kbd>
            </button>

            <div className="hidden lg:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-inner">
              <Clock className="w-3.5 h-3.5 text-zinc-400" />
              <span className="font-mono tabular-nums">{formatUptime(uptimeSeconds)}</span>
            </div>
          </div>
        </div>

        <main className="flex-1 p-4 md:p-6 max-w-6xl w-full mx-auto space-y-5">
          {children}
        </main>
      </div>
    </div>
  );
}
