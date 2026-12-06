import { useCallback, useEffect, useState } from "react";
import { Sparkles, Zap } from "lucide-react";
import { apiFetch } from "../lib/api";
import { GlassOrbIcon } from "../components/GlassPrimitives";
import type { AiStatus } from "../types";

export function AiPage({ onToast }: { onToast: (msg: string) => void }) {
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [loadError, setLoadError] = useState("");
  const [selectedModel, setSelectedModel] = useState("");
  const [prompt, setPrompt] = useState(
    "Analizza il margine RAM disponibile su MI9 con i servizi 24/7 attivi."
  );
  const [testing, setTesting] = useState(false);
  const [output, setOutput] = useState<{
    response: string;
    latency_ms: number;
    tokens_per_sec: number | null;
  } | null>(null);

  const refresh = useCallback(async () => {
    setLoadError("");
    try {
      const data = await apiFetch<AiStatus>("/api/ai/status");
      setAi(data);
      setSelectedModel((cur) => {
        if (cur && data.installed_models.some((m) => m.name === cur)) return cur;
        return data.installed_models.length > 0 ? data.installed_models[0].name : "";
      });
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Errore connessione a Ollama locale");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function handleUnload(model: string) {
    try {
      await apiFetch("/api/ai/unload", {
        method: "POST",
        body: JSON.stringify({ model }),
      });
      onToast(`${model} scaricato dalla RAM`);
      await refresh();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore unload");
    }
  }

  async function handleTest() {
    if (!selectedModel || !prompt.trim() || !ai?.online || testing) return;
    setTesting(true);
    try {
      const res = await apiFetch<{
        response: string;
        latency_ms: number;
        tokens_per_sec: number | null;
      }>("/api/ai/test", {
        method: "POST",
        body: JSON.stringify({ model: selectedModel, prompt }),
      });
      setOutput(res);
      await refresh();
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore test prompt");
    } finally {
      setTesting(false);
    }
  }

  if (loadError && !ai) {
    return (
      <div className="glass-panel rounded-[22px] p-8 text-center space-y-3 text-xs">
        <div className="text-rose-300">{loadError}</div>
        <button type="button" onClick={() => void refresh()} className="px-4 py-1.5 rounded-full glass-pill">
          Riprova
        </button>
      </div>
    );
  }

  if (!ai) {
    return (
      <div className="glass-panel rounded-[22px] p-8 text-center text-xs text-zinc-400">
        Connessione a Ollama locale...
      </div>
    );
  }

  const budget = ai.memory_budget;
  const totalGb = Math.max(1, budget.total_gb);
  const r = 46;
  const c = 2 * Math.PI * r;
  const osArc = (budget.os_and_containers_gb / totalGb) * c;
  const aiArc = (budget.ai_loaded_gb / totalGb) * c;

  return (
    <div className="space-y-5">
      {/* 16 GB Unified Memory Donut Showcase */}
      <section className="glass-panel rounded-[22px] p-5 flex flex-col sm:flex-row items-center gap-6">
        <div className="relative w-32 h-32 shrink-0 flex items-center justify-center">
          <svg viewBox="0 0 120 120" className="w-32 h-32 -rotate-90">
            <circle
              cx="60"
              cy="60"
              r={r}
              fill="none"
              stroke="rgba(255,255,255,0.08)"
              strokeWidth="11"
            />
            <circle
              cx="60"
              cy="60"
              r={r}
              fill="none"
              stroke="#818cf8"
              strokeWidth="11"
              strokeDasharray={`${osArc.toFixed(1)} ${c.toFixed(1)}`}
              strokeLinecap="round"
            />
            <circle
              cx="60"
              cy="60"
              r={r}
              fill="none"
              stroke="#c084fc"
              strokeWidth="11"
              strokeDasharray={`${aiArc.toFixed(1)} ${c.toFixed(1)}`}
              strokeDashoffset={`-${osArc.toFixed(1)}`}
              strokeLinecap="round"
            />
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
            <span className="text-base font-semibold font-mono tabular-nums">
              {budget.free_headroom_gb.toFixed(1)}
            </span>
            <span className="text-xs text-zinc-400">GB liberi</span>
          </div>
        </div>

        <div className="flex-1 min-w-0 space-y-3">
          <div>
            <h2 className="text-sm font-semibold tracking-tight">
              Budget Memoria Unificata {budget.total_gb.toFixed(0)} GB (CPU + Radeon 760M)
            </h2>
            <p className="text-xs text-zinc-400 mt-1">{budget.recommendation}</p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs font-mono tabular-nums">
            <div className="p-3 rounded-2xl glass-inner flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-indigo-400" />
                OS & Servizi
              </span>
              <span>{budget.os_and_containers_gb.toFixed(2)} GB</span>
            </div>
            <div className="p-3 rounded-2xl glass-inner flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-purple-400" />
                Modelli AI
              </span>
              <span>{budget.ai_loaded_gb.toFixed(2)} GB</span>
            </div>
            <div className="p-3 rounded-2xl glass-inner flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-emerald-400" />
                Margine
              </span>
              <span>{budget.free_headroom_gb.toFixed(2)} GB</span>
            </div>
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-panel rounded-[22px] p-5 space-y-5">
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold tracking-tight">Modelli Attivi in RAM</h2>
              <span className="text-xs font-mono px-2.5 py-0.5 rounded-full glass-inner text-zinc-400">
                {ai.loaded_models.length} caricati
              </span>
            </div>
            {ai.loaded_models.length === 0 ? (
              <div className="p-4 rounded-2xl glass-inner text-xs text-zinc-400">
                Nessun modello in RAM — memoria libera al massimo.
              </div>
            ) : (
              ai.loaded_models.map((m) => (
                <div
                  key={m.name}
                  className="p-3.5 rounded-2xl glass-inner flex items-center justify-between gap-3"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <GlassOrbIcon accent="#c084fc">
                      <Sparkles className="w-4 h-4" />
                    </GlassOrbIcon>
                    <div className="min-w-0">
                      <div className="text-xs font-mono font-semibold truncate">{m.name}</div>
                      <div className="text-xs text-zinc-400 font-mono tabular-nums">
                        {m.size_gb} GB RAM · {m.vram_gb} GB VRAM
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleUnload(m.name)}
                    className="px-3 py-1.5 rounded-full glass-pill text-xs shrink-0"
                  >
                    Scarica
                  </button>
                </div>
              ))
            )}
          </div>

          <div className="space-y-2.5">
            <h2 className="text-sm font-semibold tracking-tight">Catalogo Modelli Installati</h2>
            <div className="divide-y divide-white/10 rounded-2xl glass-inner overflow-hidden">
              {ai.installed_models.length === 0 ? (
                <div className="px-4 py-6 text-center text-xs text-zinc-500">
                  Nessun modello Ollama locale installato o servizio offline.
                </div>
              ) : (
                ai.installed_models.map((m) => (
                  <div key={m.name} className="px-4 py-3 flex items-center justify-between text-xs gap-2">
                    <span className="font-mono font-medium truncate">{m.name}</span>
                    <div className="flex items-center gap-2 font-mono tabular-nums shrink-0">
                      <span className="px-2 py-0.5 rounded-full glass-pill text-zinc-400">
                        {m.parameter_size}
                      </span>
                      <span className="px-2 py-0.5 rounded-full glass-pill text-zinc-400">
                        {m.quantization}
                      </span>
                      <span>{m.size_gb} GB</span>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        {/* Prompt Playground */}
        <div className="glass-panel rounded-[22px] p-5 flex flex-col justify-between space-y-4">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold tracking-tight">Playground Prompt Locale</h2>
              <span className="text-xs font-mono px-2.5 py-0.5 rounded-full glass-inner text-zinc-400 truncate max-w-full">
                {ai.endpoint}
              </span>
            </div>
            <select
              aria-label="Modello Ollama"
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              className="w-full px-3.5 py-2 text-xs rounded-2xl glass-inner text-zinc-100 font-mono focus:outline-none"
            >
              {ai.installed_models.length === 0 ? (
                <option value="" disabled className="bg-zinc-900">
                  Nessun modello disponibile
                </option>
              ) : (
                ai.installed_models.map((m) => (
                  <option key={m.name} value={m.name} className="bg-zinc-900">
                    {m.name} ({m.size_gb} GB)
                  </option>
                ))
              )}
            </select>
            <textarea
              rows={3}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              className="w-full px-3.5 py-2.5 text-xs rounded-2xl glass-inner text-zinc-100 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => void handleTest()}
              disabled={testing || !ai.online || !selectedModel || !prompt.trim()}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-full glass-cta text-xs font-medium disabled:opacity-50"
            >
              <Zap className="w-3.5 h-3.5" />
              <span>{testing ? "Generazione in corso..." : "Esegui su Ollama locale"}</span>
            </button>
          </div>

          <div className="p-4 rounded-2xl glass-inner text-xs space-y-2">
            <div className="flex items-center justify-between font-mono text-zinc-400">
              <span>Output Modello</span>
              <span>
                {output
                  ? `${output.latency_ms} ms${
                      output.tokens_per_sec ? ` · ${output.tokens_per_sec} tok/s` : ""
                    }`
                  : "Pronto"}
              </span>
            </div>
            <div className="leading-relaxed text-zinc-200">
              {output?.response ||
                "Invia un prompt per testare latenza e caricamento del modello nella memoria condivisa del MI9."}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
