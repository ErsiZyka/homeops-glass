import { useCallback, useEffect, useRef, useState } from "react";
import { Cpu, Activity, Terminal, Copy, Check, RefreshCw } from "lucide-react";
import { apiFetch, copyToClipboard } from "../lib/api";
import { GlassOrbIcon } from "../components/GlassPrimitives";
import type { HardwareSpecsResponse } from "../types";

interface DoctorCheck {
  name: string;
  status: "pass" | "warn" | "fail";
  detail: string;
}

interface DoctorResponse {
  overall: string;
  mode: string;
  platform: string;
  timestamp: string;
  checks: DoctorCheck[];
}

export function HardwarePage({ onToast }: { onToast: (msg: string) => void }) {
  const [data, setData] = useState<HardwareSpecsResponse | null>(null);
  const [doctor, setDoctor] = useState<DoctorResponse | null>(null);
  const [doctorLoading, setDoctorLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [copied, setCopied] = useState(false);

  const noteTimersRef = useRef<Record<string, number>>({});
  const copyTimerRef = useRef<number | null>(null);

  const loadSpecs = useCallback(async () => {
    setLoadError("");
    try {
      const [specsRes, docRes] = await Promise.all([
        apiFetch<HardwareSpecsResponse>("/api/system/specs"),
        apiFetch<DoctorResponse>("/api/agent/doctor").catch(() => null),
      ]);
      setData(specsRes);
      if (docRes) setDoctor(docRes);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Errore caricamento specifiche hardware");
    }
  }, []);

  const refreshDoctor = useCallback(async () => {
    setDoctorLoading(true);
    try {
      const res = await apiFetch<DoctorResponse>("/api/agent/doctor");
      setDoctor(res);
      onToast("Diagnostica sistema aggiornata");
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore esecuzione diagnostica");
    } finally {
      setDoctorLoading(false);
    }
  }, [onToast]);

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
        Caricamento specifiche hardware...
      </div>
    );
  }

  const doneCount = data.checklist.filter((x) => x.verified).length;
  const specMid = Math.ceil(data.specs.length / 2);
  const specColumns = [data.specs.slice(0, specMid), data.specs.slice(specMid)];

  return (
    <div className="space-y-5">
      {/* Dynamic Server Hardware Profile */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {specColumns.map((rows, colIdx) => (
          <div key={colIdx} className="glass-panel rounded-[22px] p-5 space-y-3">
            <div className="flex items-center gap-2.5">
              <GlassOrbIcon accent={colIdx === 0 ? "#38bdf8" : "#c084fc"}>
                <Cpu className="w-4 h-4" />
              </GlassOrbIcon>
              <h2 className="text-sm font-semibold tracking-tight">
                {colIdx === 0 ? "Specifiche Sistema Rilevate" : "Risorse & Piattaforma"}
              </h2>
            </div>
            <div className="divide-y divide-white/10 text-xs">
              {rows.map((r) => (
                <div key={r.component} className="py-2 flex items-center justify-between gap-3">
                  <span className="text-zinc-400">{r.component}</span>
                  <span className="font-mono text-right text-zinc-100">{r.spec}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </section>

      {/* Live System Doctor Panel */}
      {doctor && (
        <section className="glass-panel rounded-[22px] p-5 space-y-3.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <GlassOrbIcon accent="#34d399">
                <Activity className="w-4 h-4" />
              </GlassOrbIcon>
              <div>
                <h2 className="text-sm font-semibold tracking-tight">
                  Diagnostica Sistema Live
                </h2>
                <p className="text-xs text-zinc-400 font-mono">
                  {doctor.platform} · {doctor.mode} · stato {doctor.overall}
                </p>
              </div>
            </div>
            <button
              type="button"
              disabled={doctorLoading}
              onClick={() => void refreshDoctor()}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full glass-pill text-xs disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${doctorLoading ? "animate-spin" : ""}`} />
              <span>Riesegui Check</span>
            </button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 text-xs">
            {doctor.checks.map((chk) => (
              <div key={chk.name} className="p-3 rounded-2xl glass-inner space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-medium truncate">{chk.name}</span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[11px] font-mono uppercase ${
                      chk.status === "pass"
                        ? "bg-emerald-500/15 text-emerald-300"
                        : chk.status === "warn"
                          ? "bg-amber-500/15 text-amber-300"
                          : "bg-rose-500/15 text-rose-300"
                    }`}
                  >
                    {chk.status}
                  </span>
                </div>
                <div className="text-zinc-400 text-[11px] leading-relaxed">{chk.detail}</div>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 glass-panel rounded-[22px] p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold tracking-tight">
                Checklist Verifica Hardware
              </h2>
              <p className="text-xs text-zinc-400 mt-0.5">
                Annota i valori reali rilevati sul server Linux (salvati automaticamente).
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
              Esegui questo comando via SSH o dal Terminale Web sul server Ubuntu per ispezionare RAM,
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
