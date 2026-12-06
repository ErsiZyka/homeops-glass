import { useEffect, useMemo, useRef, useState } from "react";
import { Copy, Search, Terminal, X, Check, RefreshCw } from "lucide-react";
import { copyToClipboard } from "../lib/api";

export function LogDrawer({
  open,
  title,
  lines,
  onClose,
  onRefresh,
}: {
  open: boolean;
  title: string;
  lines: string[];
  onClose: () => void;
  onRefresh?: () => void;
}) {
  const [filter, setFilter] = useState("");
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    setFilter("");
  }, [open, title]);

  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearTimeout(timerRef.current);
    };
  }, []);

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return q ? lines.filter((l) => l.toLowerCase().includes(q)) : lines;
  }, [lines, filter]);

  if (!open) return null;

  async function copyAll() {
    const ok = await copyToClipboard(lines.join("\n"));
    if (ok) {
      setCopied(true);
      if (timerRef.current) window.clearTimeout(timerRef.current);
      timerRef.current = window.setTimeout(() => setCopied(false), 1600);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end sm:p-3.5"
      role="dialog"
      aria-modal="true"
      aria-label={`Log ${title}`}
      data-testid="log-drawer"
    >
      <div
        className="fixed inset-0 bg-black/50 backdrop-blur-sm"
        onClick={onClose}
      />
      <div className="relative z-10 w-full max-w-xl glass-modal sm:rounded-[24px] flex flex-col h-full overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-white/10">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-full glass-inner flex items-center justify-center text-sky-400">
              <Terminal className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="text-xs text-zinc-400">Stream stdout / stderr</div>
              <div className="text-sm font-semibold font-mono truncate">{title}</div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {onRefresh && (
              <button
                type="button"
                aria-label="Aggiorna log"
                onClick={onRefresh}
                className="p-2 rounded-full glass-pill text-zinc-300"
                title="Aggiorna log"
              >
                <RefreshCw className="w-3.5 h-3.5" />
              </button>
            )}
            <button
              type="button"
              onClick={() => void copyAll()}
              className="inline-flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-full glass-pill"
            >
              {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
              <span>{copied ? "Copiato" : "Copia"}</span>
            </button>
            <button
              type="button"
              aria-label="Chiudi log"
              onClick={onClose}
              className="p-2 rounded-full glass-pill"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        <div className="px-5 py-2.5 border-b border-white/10 flex items-center gap-2 bg-black/20">
          <Search className="w-3.5 h-3.5 text-zinc-400" />
          <input
            type="text"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filtra righe di log..."
            className="flex-1 bg-transparent text-xs text-zinc-100 focus:outline-none"
          />
        </div>

        <div className="flex-1 overflow-y-auto p-5 font-mono text-xs leading-6 space-y-1.5">
          {filtered.length === 0 ? (
            <div className="text-zinc-500">Nessuna riga di log disponibile.</div>
          ) : (
            filtered.map((line, i) => {
              let color = "text-zinc-200";
              if (line.includes("[OK]") || line.includes("healthy")) color = "text-emerald-300";
              else if (line.includes("[WARN]")) color = "text-amber-300";
              else if (line.includes("[ERR]") || line.includes("ERROR")) color = "text-rose-300";
              else if (line.includes("[INFO]") || line.includes("INFO")) color = "text-zinc-400";
              return (
                <div key={i} className={`${color} break-all`}>
                  {line}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
