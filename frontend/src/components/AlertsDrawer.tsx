import { Bell, Check, RefreshCw, X, AlertTriangle, Info } from "lucide-react";
import type { AlertItem } from "../types";

export function AlertsDrawer({
  open,
  alerts,
  onClose,
  onAck,
  onEvaluate,
}: {
  open: boolean;
  alerts: AlertItem[];
  onClose: () => void;
  onAck: (id: string) => void;
  onEvaluate: () => void;
}) {
  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end sm:p-3.5"
      role="dialog"
      aria-modal="true"
      aria-label="Centro Notifiche e Alert"
      data-testid="alerts-drawer"
    >
      <div className="fixed inset-0 bg-black/50 backdrop-blur-sm" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md glass-modal sm:rounded-[24px] flex flex-col h-full overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-white/10">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-full glass-inner flex items-center justify-center text-amber-300">
              <Bell className="w-4 h-4" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight">Centro Notifiche & Alert</div>
              <div className="text-xs text-zinc-400">{alerts.length} alert attivi</div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              aria-label="Valuta soglie ora"
              onClick={onEvaluate}
              className="p-2 rounded-full glass-pill text-zinc-300"
              title="Valuta soglie ora"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              aria-label="Chiudi centro notifiche"
              onClick={onClose}
              className="p-2 rounded-full glass-pill"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-3">
          {alerts.length === 0 ? (
            <div className="p-6 rounded-2xl glass-inner text-center text-xs text-zinc-400">
              Nessun alert attivo. Tutti i servizi e le risorse del server sono nella norma.
            </div>
          ) : (
            alerts.map((a) => (
              <div
                key={a.id}
                className="p-3.5 rounded-2xl glass-inner space-y-2 border border-white/10"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {a.severity === "info" ? (
                      <Info className="w-4 h-4 shrink-0 text-sky-400" />
                    ) : (
                      <AlertTriangle
                        className={`w-4 h-4 shrink-0 ${
                          a.severity === "critical" ? "text-rose-400" : "text-amber-300"
                        }`}
                      />
                    )}
                    <span className="text-xs font-semibold">{a.title}</span>
                  </div>
                  <span className="text-xs font-mono text-zinc-500">{a.source}</span>
                </div>
                <p className="text-xs text-zinc-300 leading-relaxed">{a.message}</p>
                <div className="flex items-center justify-between pt-1">
                  <span className="text-xs font-mono text-zinc-500">
                    {a.created_at.replace("T", " ")}
                  </span>
                  <button
                    type="button"
                    onClick={() => onAck(a.id)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill text-xs text-emerald-300"
                  >
                    <Check className="w-3 h-3" />
                    <span>Conferma</span>
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
