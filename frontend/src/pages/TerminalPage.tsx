import { useEffect, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { RotateCw, Trash2, Terminal as TerminalIcon } from "lucide-react";
import { buildWsUrl } from "../lib/api";

const QUICK_COMMANDS = [
  { label: "docker ps", cmd: "docker ps\r" },
  { label: "df -h", cmd: "df -h\r" },
  { label: "free -h", cmd: "free -h\r" },
  { label: "ollama list", cmd: "ollama list\r" },
  { label: "ls /srv/projects", cmd: "ls /srv/projects\r" },
  { label: "neofetch", cmd: "neofetch\r" },
];

export function TerminalPage() {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const termRef = useRef<XTerm | null>(null);
  const [connected, setConnected] = useState(false);
  const [sessionKey, setSessionKey] = useState(0);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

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

    const ws = new WebSocket(buildWsUrl("/ws/terminal"));
    wsRef.current = ws;

    ws.onopen = () => {
      setConnected(true);
      fitAddon.fit();
      ws.send(JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }));
      term.focus();
    };
    ws.onmessage = (ev) => {
      term.write(typeof ev.data === "string" ? ev.data : "");
    };
    ws.onclose = () => {
      setConnected(false);
      term.writeln("\r\n\x1b[33m[Sessione terminale chiusa]\x1b[0m");
    };
    ws.onerror = () => {
      setConnected(false);
    };

    const disp = term.onData((data) => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(data);
      }
    });

    const ro = new ResizeObserver(() => {
      fitAddon.fit();
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }));
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      disp.dispose();
      ws.close();
      term.dispose();
    };
  }, [sessionKey]);

  function sendQuick(cmd: string) {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(cmd);
      termRef.current?.focus();
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {QUICK_COMMANDS.map((q) => (
            <button
              key={q.label}
              onClick={() => sendQuick(q.cmd)}
              className="px-3 py-1.5 rounded-full glass-pill text-xs font-mono text-zinc-200"
            >
              {q.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2 text-xs">
          <button
            onClick={() => termRef.current?.clear()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill"
          >
            <Trash2 className="w-3.5 h-3.5" />
            <span>Pulisci</span>
          </button>
          <button
            onClick={() => setSessionKey((k) => k + 1)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill"
          >
            <RotateCw className="w-3.5 h-3.5" />
            <span>Riconnetti</span>
          </button>
        </div>
      </div>

      {/* macOS Frosted Glass Terminal Frame */}
      <div className="glass-panel rounded-[24px] overflow-hidden">
        <div className="px-4 py-3 border-b border-white/10 bg-white/[0.03] flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-1.5">
              <span className="w-3 h-3 rounded-full bg-rose-400/80" />
              <span className="w-3 h-3 rounded-full bg-amber-400/80" />
              <span className="w-3 h-3 rounded-full bg-emerald-400/80" />
            </div>
            <div className="flex items-center gap-1.5 text-xs font-mono text-zinc-300">
              <TerminalIcon className="w-3.5 h-3.5 text-sky-400" />
              <span>mi9@ubuntu: /srv/projects</span>
            </div>
          </div>
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-mono ${
              connected
                ? "bg-emerald-500/15 text-emerald-300"
                : "bg-zinc-500/20 text-zinc-400"
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                connected ? "bg-emerald-400" : "bg-zinc-400"
              }`}
            />
            {connected ? "Connesso" : "Disconnesso"}
          </span>
        </div>

        <div ref={containerRef} className="h-[460px] w-full p-3 bg-[#07090f]" />
      </div>
    </div>
  );
}
