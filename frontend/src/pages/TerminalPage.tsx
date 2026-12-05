import React, { useEffect, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { Plus, RotateCw, Trash2, Terminal as TerminalIcon, X, Server } from "lucide-react";
import { apiFetch, buildWsUrl } from "../lib/api";
import type { SshProfile } from "../types";

interface TermSession {
  id: string;
  label: string;
  profileId: string;
  reconnectNonce: number;
}

const QUICK_COMMANDS = [
  { label: "docker ps", cmd: "docker ps\r" },
  { label: "df -h", cmd: "df -h\r" },
  { label: "free -h", cmd: "free -h\r" },
  { label: "ollama list", cmd: "ollama list\r" },
  { label: "ls /srv/projects", cmd: "ls /srv/projects\r" },
  { label: "neofetch", cmd: "neofetch\r" },
];

function TerminalPane({
  session,
  active,
  onStatusChange,
  quickCmdRef,
}: {
  session: TermSession;
  active: boolean;
  onStatusChange: (id: string, connected: boolean) => void;
  quickCmdRef: React.MutableRefObject<((cmd: string) => void) | null>;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const termRef = useRef<XTerm | null>(null);
  const fitRef = useRef<FitAddon | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    let disposed = false;

    const term = new XTerm({
      cursorBlink: true,
      fontFamily: "JetBrains Mono, SF Mono, ui-monospace, monospace",
      fontSize: 13,
      lineHeight: 1.35,
      theme: {
        background: "#07090f",
        foreground: "#e4e4e7",
        cursor: "#38bdf8",
        selectionBackground: "rgba(56, 189, 248, 0.28)",
      },
    });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(el);
    fitAddon.fit();
    termRef.current = term;
    fitRef.current = fitAddon;

    const profileParam = session.profileId ? `?profile_id=${encodeURIComponent(session.profileId)}` : "";
    const ws = new WebSocket(buildWsUrl(`/ws/terminal${profileParam}`));
    wsRef.current = ws;

    ws.onopen = () => {
      if (disposed) return;
      onStatusChange(session.id, true);
      fitAddon.fit();
      ws.send(JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }));
      if (active) term.focus();
    };
    ws.onmessage = (ev) => {
      term.write(typeof ev.data === "string" ? ev.data : "");
    };
    ws.onclose = () => {
      onStatusChange(session.id, false);
      term.writeln("\r\n\x1b[33m[Sessione terminale chiusa]\x1b[0m");
    };
    ws.onerror = () => onStatusChange(session.id, false);

    const disp = term.onData((data) => {
      if (ws.readyState === WebSocket.OPEN) ws.send(data);
    });

    const ro = new ResizeObserver(() => {
      fitAddon.fit();
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }));
      }
    });
    ro.observe(el);

    return () => {
      disposed = true;
      ro.disconnect();
      disp.dispose();
      ws.close();
      term.dispose();
    };
  }, [session.id, session.profileId, session.reconnectNonce]);

  useEffect(() => {
    if (active) {
      fitRef.current?.fit();
      termRef.current?.focus();
      quickCmdRef.current = (cmd: string) => {
        if (cmd === "__CLEAR__") {
          termRef.current?.clear();
          return;
        }
        if (wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(cmd);
          termRef.current?.focus();
        }
      };
    }
  }, [active, quickCmdRef]);

  return (
    <div
      ref={containerRef}
      className={`h-[460px] w-full p-3 bg-[#07090f] ${active ? "block" : "hidden"}`}
    />
  );
}

export function TerminalPage({ onToast }: { onToast: (msg: string) => void }) {
  const [profiles, setProfiles] = useState<SshProfile[]>([]);
  const [selectedProfile, setSelectedProfile] = useState("");
  const [sessions, setSessions] = useState<TermSession[]>([
    { id: "tab-1", label: "Sessione 1", profileId: "", reconnectNonce: 0 },
  ]);
  const [activeId, setActiveId] = useState("tab-1");
  const [statusMap, setStatusMap] = useState<Record<string, boolean>>({});
  const [modalOpen, setModalOpen] = useState(false);

  const [pName, setPName] = useState("");
  const [pHost, setPHost] = useState("");
  const [pPort, setPPort] = useState("22");
  const [pUser, setPUser] = useState("ubuntu");
  const [pAuth, setPAuth] = useState<"key_path" | "private_key" | "password">("key_path");
  const [pSecret, setPSecret] = useState("");

  const quickCmdRef = useRef<((cmd: string) => void) | null>(null);

  async function loadProfiles() {
    const res = await apiFetch<{ profiles: SshProfile[] }>("/api/ssh/profiles");
    setProfiles(res.profiles);
    if (!selectedProfile && res.profiles.length > 0) {
      setSelectedProfile(res.profiles[0].id);
    }
  }

  useEffect(() => {
    loadProfiles().catch(() => {});
  }, []);

  function addSession() {
    const idx = sessions.length + 1;
    const id = `tab-${Date.now()}`;
    const prof = profiles.find((p) => p.id === selectedProfile);
    setSessions((prev) => [
      ...prev,
      {
        id,
        label: prof ? `${prof.username}@${prof.host}` : `Sessione ${idx}`,
        profileId: selectedProfile,
        reconnectNonce: 0,
      },
    ]);
    setActiveId(id);
  }

  function closeSession(id: string) {
    if (sessions.length <= 1) return;
    const next = sessions.filter((s) => s.id !== id);
    setSessions(next);
    if (activeId === id) setActiveId(next[0].id);
  }

  function reconnectActive() {
    setSessions((prev) =>
      prev.map((s) =>
        s.id === activeId ? { ...s, reconnectNonce: s.reconnectNonce + 1 } : s
      )
    );
  }

  async function createProfile(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await apiFetch<{ profile: SshProfile }>("/api/ssh/profiles", {
        method: "POST",
        body: JSON.stringify({
          name: pName,
          host: pHost,
          port: Number(pPort) || 22,
          username: pUser,
          auth_type: pAuth,
          secret: pSecret,
        }),
      });
      onToast(`Profilo SSH '${res.profile.name}' salvato`);
      setModalOpen(false);
      setPName("");
      setPHost("");
      setPSecret("");
      await loadProfiles();
      setSelectedProfile(res.profile.id);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore salvataggio profilo SSH");
    }
  }

  async function deleteProfile(id: string) {
    try {
      await apiFetch(`/api/ssh/profiles/${id}`, { method: "DELETE" });
      onToast("Profilo SSH rimosso");
      await loadProfiles();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Impossibile eliminare profilo");
    }
  }

  const activeConnected = Boolean(statusMap[activeId]);

  return (
    <div className="space-y-4">
      {/* SSH Profile & Quick Commands Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full glass-inner">
            <Server className="w-3.5 h-3.5 text-sky-400" />
            <select
              value={selectedProfile}
              onChange={(e) => setSelectedProfile(e.target.value)}
              className="bg-transparent text-xs text-zinc-100 focus:outline-none"
            >
              <option value="" className="bg-zinc-900">
                Shell Locale / Preview
              </option>
              {profiles.map((p) => (
                <option key={p.id} value={p.id} className="bg-zinc-900">
                  {p.name} ({p.username}@{p.host}:{p.port})
                </option>
              ))}
            </select>
          </div>
          <button
            onClick={addSession}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full glass-cta font-medium"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Nuova Sessione</span>
          </button>
          <button
            onClick={() => setModalOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill"
          >
            <span>+ Profilo SSH</span>
          </button>
          {selectedProfile && selectedProfile !== "env-host" && (
            <button
              onClick={() => deleteProfile(selectedProfile)}
              className="p-1.5 rounded-full glass-pill text-zinc-400 hover:text-rose-300"
              title="Elimina profilo selezionato"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        <div className="flex items-center gap-2 text-xs">
          <button
            onClick={() => quickCmdRef.current?.("__CLEAR__")}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill"
          >
            <Trash2 className="w-3.5 h-3.5" />
            <span>Pulisci</span>
          </button>
          <button
            onClick={reconnectActive}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill"
          >
            <RotateCw className="w-3.5 h-3.5" />
            <span>Riconnetti</span>
          </button>
        </div>
      </div>

      {/* Quick Command Pills */}
      <div className="flex flex-wrap items-center gap-1.5">
        {QUICK_COMMANDS.map((q) => (
          <button
            key={q.label}
            onClick={() => quickCmdRef.current?.(q.cmd)}
            className="px-3 py-1 rounded-full glass-pill text-xs font-mono text-zinc-300"
          >
            {q.label}
          </button>
        ))}
      </div>

      {/* Multi-Tab Frosted Glass Terminal Window */}
      <div className="glass-panel rounded-[24px] overflow-hidden">
        <div className="px-4 py-2.5 border-b border-white/10 bg-white/[0.03] flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-3 overflow-x-auto">
            <div className="flex items-center gap-1.5 shrink-0">
              <span className="w-3 h-3 rounded-full bg-rose-400/80" />
              <span className="w-3 h-3 rounded-full bg-amber-400/80" />
              <span className="w-3 h-3 rounded-full bg-emerald-400/80" />
            </div>
            <div className="flex items-center gap-1.5">
              {sessions.map((s) => {
                const isAct = s.id === activeId;
                return (
                  <div
                    key={s.id}
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-mono cursor-pointer border ${
                      isAct
                        ? "glass-nav-active text-white"
                        : "border-transparent text-zinc-400 hover:text-zinc-200"
                    }`}
                    onClick={() => setActiveId(s.id)}
                  >
                    <TerminalIcon className="w-3 h-3 text-sky-400" />
                    <span>{s.label}</span>
                    {sessions.length > 1 && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          closeSession(s.id);
                        }}
                        className="text-zinc-400 hover:text-white"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-mono ${
              activeConnected
                ? "bg-emerald-500/15 text-emerald-300"
                : "bg-zinc-500/20 text-zinc-400"
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                activeConnected ? "bg-emerald-400" : "bg-zinc-400"
              }`}
            />
            {activeConnected ? "Connesso" : "Disconnesso"}
          </span>
        </div>

        {sessions.map((s) => (
          <TerminalPane
            key={s.id}
            session={s}
            active={s.id === activeId}
            onStatusChange={(id, ok) => setStatusMap((prev) => ({ ...prev, [id]: ok }))}
            quickCmdRef={quickCmdRef}
          />
        ))}
      </div>

      {/* Add SSH Profile Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setModalOpen(false)} />
          <form onSubmit={createProfile} className="relative z-10 w-full max-w-md rounded-[26px] glass-modal p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Nuovo Profilo SSH (cifrato a riposo)</h3>
              <button type="button" onClick={() => setModalOpen(false)} className="p-1.5 rounded-full glass-pill">
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <input
                required
                placeholder="Nome profilo (es. MI9 Ubuntu LAN)"
                value={pName}
                onChange={(e) => setPName(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
              />
              <div className="grid grid-cols-3 gap-2">
                <input
                  required
                  placeholder="Host / IP"
                  value={pHost}
                  onChange={(e) => setPHost(e.target.value)}
                  className="col-span-2 px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
                />
                <input
                  required
                  placeholder="Porta"
                  value={pPort}
                  onChange={(e) => setPPort(e.target.value)}
                  className="px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <input
                  required
                  placeholder="Username"
                  value={pUser}
                  onChange={(e) => setPUser(e.target.value)}
                  className="px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
                />
                <select
                  value={pAuth}
                  onChange={(e) => setPAuth(e.target.value as typeof pAuth)}
                  className="px-3 py-2.5 rounded-2xl glass-inner text-zinc-100 focus:outline-none"
                >
                  <option value="key_path" className="bg-zinc-900">Percorso chiave</option>
                  <option value="private_key" className="bg-zinc-900">Chiave privata PEM</option>
                  <option value="password" className="bg-zinc-900">Password</option>
                </select>
              </div>
              <textarea
                rows={3}
                placeholder={
                  pAuth === "key_path"
                    ? "/app/ssh/mi9_ed25519"
                    : pAuth === "private_key"
                      ? "-----BEGIN OPENSSH PRIVATE KEY-----"
                      : "Password SSH"
                }
                value={pSecret}
                onChange={(e) => setPSecret(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
              />
            </div>
            <button type="submit" className="w-full py-2.5 rounded-full glass-cta text-xs font-medium">
              Salva Profilo SSH
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
