import { AlertTriangle, X } from "lucide-react";

export function ConfirmModal({
  open,
  title,
  message,
  confirmLabel = "Conferma operazione",
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={onCancel} />
      <div className="relative z-10 w-full max-w-sm rounded-[24px] glass-modal p-6 space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-full bg-rose-500/20 border border-rose-400/30 flex items-center justify-center text-rose-300">
              <AlertTriangle className="w-4 h-4" />
            </div>
            <h3 className="text-sm font-semibold tracking-tight">{title}</h3>
          </div>
          <button onClick={onCancel} className="p-1.5 rounded-full glass-pill">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
        <p className="text-xs text-zinc-300 leading-relaxed">{message}</p>
        <div className="flex items-center justify-end gap-2 pt-1 text-xs">
          <button onClick={onCancel} className="px-3.5 py-2 rounded-full glass-pill">
            Annulla
          </button>
          <button
            onClick={onConfirm}
            className="px-4 py-2 rounded-full bg-rose-500 hover:bg-rose-400 text-white font-medium"
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
