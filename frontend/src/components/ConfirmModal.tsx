import { useEffect, useState } from "react";
import { AlertTriangle, Lock, X } from "lucide-react";
import { requestStepUpToken } from "../lib/api";

export function ConfirmModal({
  open,
  title,
  message,
  confirmLabel = "Conferma operazione",
  requireStepUp = false,
  stepUpAction = "",
  stepUpResource = "*",
  busy = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  requireStepUp?: boolean;
  stepUpAction?: string;
  stepUpResource?: string;
  busy?: boolean;
  onConfirm: (stepUpToken?: string) => void | Promise<void>;
  onCancel: () => void;
}) {
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) {
      setPassword("");
      setError("");
      setSubmitting(false);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) {
        onCancel();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, submitting, onCancel]);

  if (!open) return null;

  async function handleConfirm() {
    if (submitting || busy) return;
    setError("");
    if (!requireStepUp) {
      await onConfirm();
      return;
    }
    if (!password.trim()) {
      setError("Inserisci la password amministratore per confermare.");
      return;
    }
    setSubmitting(true);
    try {
      const token = await requestStepUpToken(password, stepUpAction || "destructive_op", stepUpResource || "*");
      setPassword("");
      await onConfirm(token);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verifica password fallita");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      data-testid="confirm-modal"
    >
      <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => !submitting && onCancel()} />
      <div className="relative z-10 w-full max-w-sm rounded-[24px] glass-modal p-6 space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-full bg-rose-500/20 border border-rose-400/30 flex items-center justify-center text-rose-300">
              <AlertTriangle className="w-4 h-4" />
            </div>
            <h3 className="text-sm font-semibold tracking-tight">{title}</h3>
          </div>
          <button
            type="button"
            aria-label="Chiudi conferma"
            onClick={onCancel}
            disabled={submitting}
            className="p-1.5 rounded-full glass-pill"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>

        <p className="text-xs text-zinc-300 leading-relaxed">{message}</p>

        {requireStepUp && (
          <div className="space-y-2 pt-1">
            <label htmlFor="stepup-pw-input" className="text-xs text-zinc-400 flex items-center gap-1.5">
              <Lock className="w-3.5 h-3.5 text-sky-400" />
              <span>Conferma password amministratore</span>
            </label>
            <input
              id="stepup-pw-input"
              data-testid="stepup-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void handleConfirm();
                }
              }}
              placeholder="Password account admin..."
              className="w-full px-3.5 py-2 rounded-2xl glass-inner text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
            />
            {error && (
              <div
                data-testid="stepup-error"
                className="text-xs text-rose-300 bg-rose-500/15 border border-rose-400/30 rounded-xl px-3 py-2"
              >
                {error}
              </div>
            )}
          </div>
        )}

        <div className="flex items-center justify-end gap-2 pt-1 text-xs">
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting || busy}
            className="px-3.5 py-2 rounded-full glass-pill disabled:opacity-50"
          >
            Annulla
          </button>
          <button
            type="button"
            data-testid="stepup-confirm-btn"
            onClick={() => void handleConfirm()}
            disabled={submitting || busy}
            aria-busy={submitting || busy}
            className="px-4 py-2 rounded-full bg-rose-500 hover:bg-rose-400 text-white font-medium disabled:opacity-50"
          >
            {submitting || busy ? "Verifica..." : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
