import { useCallback, useEffect, useRef, useState } from "react";
import { Cpu, Monitor, MemoryStick, Shield, Terminal, Copy, Check } from "lucide-react";
import { apiFetch, copyToClipboard } from "../lib/api";
import { GlassOrbIcon } from "../components/GlassPrimitives";
import type { HardwareSpecsResponse } from "../types";

export function HardwarePage({ onToast }: { onToast: (msg: string) => void }) {
  const [data, setData] = useState<HardwareSpecsResponse | null>(null);
  const [loadError, setLoadError] = useState("");
  const [copied, setCopied] = useState(false);

  const noteTimersRef = useRef<Record<string, number>>({});
  const copyTimerRef = useRef<number | null>(null);

  const loadSpecs = useCallback(async () => {
    setLoadError("");
    try {
      const res = await apiFetch<HardwareSpecsResponse>("/api/system/specs");
      setData(res);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Errore caricamento specifiche MI9");
    }
  }, []);

  useEffect(() => {
    void loadSpecs();
    return () => {
      Object.values(noteTimersRef.current).forEach((t) => window.clearTimeout(t));
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    };
  }, [loadSpecs]);

  async function persistChecklist(
    itemId: string,
    verified: boolean,
    notes: string,
    prevSnapshot: HardwareSpecsResponse
  ) {
    try {
      await apiFetch(`/api/system/specs/checklist/${encodeURIComponent(itemId)}`, {
        method: "PUT",
        body: JSON.stringify({ verified, notes }),
      });
    } catch {
      setData(prevSnapshot);
      onToast("Errore salvataggio checklist (modifiche ripristinate)");
    }
  }

  function handleVerifiedChange(itemId: string, verified: boolean, notes: string) {
    if (!data) return;
    const prevSnapshot = data;
    setData({
      ...data,
      checklist: data.checklist.map((item) =>
        item.id === itemId ? { ...item, verified, notes } : item
      ),
    });
    void persistChecklist(itemId, verified, notes, prevSnapshot);
  }

  function handleNotesChange(itemId: string, verified: boolean, notes: string) {
    if (!data) return;
    const prevSnapshot = data;
    setData({
      ...data,
      checklist: data.checklist.map((item) =>
        item.id === itemId ? { ...item, verified, notes } : item
      ),
    });
    if (noteTimersRef.current[itemId]) {
      window.clearTimeout(noteTimersRef.current[itemId]);
    }
    noteTimersRef.current[itemId] = window.setTimeout(() => {
      void persistChecklist(itemId, verified, notes, prevSnapshot);
    }, 500);
  }

  async function copyAudit() {
    const ok = await copyToClipboard("sudo bash scripts/check_mi9_hardware.sh");
    if (!ok) {
      onToast("Copia negli appunti non riuscita");
      return;
    }
    setCopied(true);
    onToast("Comando SSH copiato");
    if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => setCopied(false), 1500);
  }

  if (loadError && !data) {
    return (
      <div className="glass-panel rounded-[22px] p-8 text-center space-y-3 text-xs">
        <div className="text-rose-300">{loadError}</div>
        <button type="button" onClick={() => void loadSpecs()} className="px-4 py-1.5 rounded-full glass-pill">
          Riprova
        </button>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="glass-panel rounded-[22px] p-8 text-center text-xs text-zinc-400">
        Caricamento specifiche MI9...
      </div>
    );
  }

  const doneCount = data.checklist.filter((x) => x.verified).length;

  return (
    <div className="space-y-5">
      {/* Blueprint Cards */}
      <section className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        {[
          {
            title: "Compute · Zen 4",
            accent: "#38bdf8",
            icon: <Cpu className="w-4 h-4" />,
            rows: [
              ["Modello", "MI9"],
              ["CPU", "Ryzen 5 7640HS (4 nm)"],
              ["Core / Thread", "6C / 12T"],
              ["Clock", "4,3 – 5,0 GHz"],
              ["Cache", "6 MB L2 · 16 MB L3"],
              ["TDP", "35–54 W"],
            ],
          },
          {
            title: "Grafica · RDNA 3",
            accent: "#c084fc",
            icon: <Monitor className="w-4 h-4" />,
            rows: [
              ["iGPU", "AMD Radeon 760M"],
              ["Architettura", "RDNA 3"],
              ["Compute Unit", "8 CU"],
              ["Frequenza", "2,6 GHz"],
            ],
          },
          {
            title: "Memoria & Disco",
            accent: "#818cf8",
            icon: <MemoryStick className="w-4 h-4" />,
            rows: [
              ["RAM", "16 GB"],
              ["SSD", "256 GB"],
              ["OS previsto", "Ubuntu Server"],
            ],
          },
          {
            title: "Utilizzo 24/7",
            accent: "#34d399",
            icon: <Shield className="w-4 h-4" />,
            rows: [
              ["Infra", "Docker & Coolify"],
              ["Bot & Script", "Telegram + Python"],
              ["Web & DB", "Siti, API, Backup"],
              ["AI", "Modelli locali Ollama"],
            ],
          },
        ].map((card) => (
          <div key={card.title} className="glass-panel rounded-[22px] p-4 space-y-3">
            <div className="flex items-center gap-2.5">
              <GlassOrbIcon accent={card.accent}>{card.icon}</GlassOrbIcon>
              <h3 className="text-xs font-semibold tracking-tight">{card.title}</h3>
            </div>
            <div className="divide-y divide-white/10 text-xs">
              {card.rows.map(([k, v]) => (
                <div key={k} className="py-1.5 flex items-center justify-between gap-2">
                  <span className="text-zinc-400">{k}</span>
                  <span className="font-mono text-right">{v}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 glass-panel rounded-[22px] p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold tracking-tight">
                Checklist "Ancora da verificare"
              </h2>
              <p className="text-xs text-zinc-400 mt-0.5">
                Annota i valori reali rilevati su Ubuntu Server (salvati automaticamente).
              </p>
            </div>
            <span className="text-xs font-mono px-3 py-1 rounded-full glass-inner">
              {doneCount} / {data.checklist.length} verificati
            </span>
          </div>

          <div className="space-y-2.5">
            {data.checklist.map((item) => (
              <div key={item.id} className="p-3.5 rounded-2xl glass-inner space-y-2">
                <label className="flex items-start gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={item.verified}
                    onChange={(e) => handleVerifiedChange(item.id, e.target.checked, item.notes)}
                    className="mt-0.5 accent-sky-400"
                  />
                  <div>
                    <div
                      className={`text-xs font-medium ${
                        item.verified ? "line-through text-zinc-500" : ""
                      }`}
                    >
                      {item.label}
                    </div>
                    <div className="text-xs text-zinc-400">{item.expected}</div>
                  </div>
                </label>
                <input
                  type="text"
                  data-testid={`checklist-note-${item.id}`}
                  value={item.notes}
                  onChange={(e) => handleNotesChange(item.id, item.verified, e.target.value)}
                  placeholder="Valore rilevato (es. DDR5 5600 MT/s, Dual 2.5 GbE...)"
                  className="w-full px-3 py-1.5 text-xs rounded-xl glass-inner text-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
                />
              </div>
            ))}
          </div>
        </div>

        <div className="glass-panel rounded-[22px] p-5 flex flex-col justify-between space-y-4">
          <div className="space-y-3">
            <div className="flex items-center gap-2.5">
              <GlassOrbIcon accent="#38bdf8">
                <Terminal className="w-4 h-4" />
              </GlassOrbIcon>
              <div>
                <h3 className="text-sm font-semibold tracking-tight">Audit Automatico</h3>
                <p className="text-xs text-zinc-400">Script incluso nel progetto</p>
              </div>
            </div>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Esegui questo comando via SSH o dal Terminale Web sul Mini PC MI9 per ispezionare RAM,
              Ethernet, Wi-Fi e slot M.2.
            </p>
            <div className="p-3 rounded-2xl glass-inner font-mono text-xs break-all text-zinc-200">
              sudo bash scripts/check_mi9_hardware.sh
            </div>
          </div>

          <button
            type="button"
            onClick={() => void copyAudit()}
            className="inline-flex items-center justify-center gap-2 w-full py-2.5 px-4 rounded-full glass-pill text-xs font-medium"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
            <span>{copied ? "Copiato" : "Copia comando SSH"}</span>
          </button>
        </div>
      </section>
    </div>
  );
}
