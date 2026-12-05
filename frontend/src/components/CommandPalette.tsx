import { useEffect, useMemo, useState } from "react";
import { Search } from "lucide-react";
import type { TabId } from "../types";

export interface CommandAction {
  id: string;
  label: string;
  hint: string;
  run: () => void;
}

export function CommandPalette({
  open,
  onClose,
  onNavigate,
  extraActions,
}: {
  open: boolean;
  onClose: () => void;
  onNavigate: (tab: TabId) => void;
  extraActions: CommandAction[];
}) {
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (open) setQuery("");
  }, [open]);

  const actions = useMemo<CommandAction[]>(() => {
    const navs: CommandAction[] = [
      { id: "nav-overview", label: "Vai a: Panoramica", hint: "Sistema", run: () => onNavigate("overview") },
      { id: "nav-terminal", label: "Apri Terminale SSH multi-tab", hint: "Shell", run: () => onNavigate("terminal") },
      { id: "nav-files", label: "Apri File Manager", hint: "File", run: () => onNavigate("files") },
      { id: "nav-processes", label: "Vai a: Processi & Servizi Systemd", hint: "OS", run: () => onNavigate("processes") },
      { id: "nav-coolify", label: "Vai a: Coolify & Progetti", hint: "Deploy", run: () => onNavigate("coolify") },
      { id: "nav-docker", label: "Vai a: Container Docker", hint: "Docker", run: () => onNavigate("docker") },
      { id: "nav-workloads", label: "Vai a: Bot Telegram & Script", hint: "Automazioni", run: () => onNavigate("workloads") },
      { id: "nav-ai", label: "Vai a: AI Locale (Ollama)", hint: "16 GB RAM", run: () => onNavigate("ai") },
      { id: "nav-ops", label: "Vai a: Database & Backup", hint: "Storage", run: () => onNavigate("ops") },
      { id: "nav-security", label: "Vai a: Sicurezza, Token & Audit Log", hint: "Agenti", run: () => onNavigate("security") },
      { id: "nav-hardware", label: "Vai a: Specifiche Hardware MI9", hint: "Audit", run: () => onNavigate("hardware") },
    ];
    return [...navs, ...extraActions];
  }, [onNavigate, extraActions]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q
      ? actions.filter(
          (a) =>
            a.label.toLowerCase().includes(q) || a.hint.toLowerCase().includes(q)
        )
      : actions;
  }, [actions, query]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-16 sm:pt-24 p-4">
      <div className="fixed inset-0 bg-black/55 backdrop-blur-md" onClick={onClose} />
      <div className="relative z-10 w-full max-w-lg rounded-[24px] glass-modal overflow-hidden">
        <div className="flex items-center gap-2.5 px-5 py-3.5 border-b border-white/10">
          <Search className="w-4 h-4 text-zinc-400" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            autoFocus
            placeholder="Vai a sezione, apri terminale, file manager, sicurezza..."
            className="flex-1 bg-transparent text-xs text-zinc-100 focus:outline-none"
          />
          <button
            onClick={onClose}
            className="text-xs px-2.5 py-0.5 rounded-full glass-inner text-zinc-400 font-mono"
          >
            Esc
          </button>
        </div>
        <div className="max-h-72 overflow-y-auto p-2.5 space-y-1">
          {filtered.map((item) => (
            <button
              key={item.id}
              onClick={() => {
                item.run();
                onClose();
              }}
              className="w-full px-3.5 py-2.5 rounded-2xl hover:bg-white/10 flex items-center justify-between text-xs text-left transition-colors"
            >
              <span>{item.label}</span>
              <span className="text-zinc-400 font-mono">{item.hint}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
