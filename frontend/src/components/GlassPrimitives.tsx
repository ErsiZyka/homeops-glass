import React from "react";

export function StatusPill({ status }: { status: string }) {
  const norm = status.toLowerCase();
  const isOk =
    norm === "running" ||
    norm === "online" ||
    norm === "success" ||
    norm.startsWith("running");
  const isWarn = norm === "idle";
  const isNeutral = norm === "not_installed" || norm === "unknown";
  const isErr = norm === "error" || norm === "failed";

  const color = isOk ? "#34d399" : isWarn ? "#fbbf24" : isNeutral ? "#94a3b8" : "#f87171";
  const label = isOk
    ? norm.includes("healthy")
      ? "Attivo · Healthy"
      : "Attivo"
    : isWarn
      ? "Schedulato"
      : norm === "not_installed"
        ? "Non installato"
        : norm === "unknown"
          ? "Sconosciuto"
          : isErr
            ? "Errore"
            : "Fermo";

  return (
    <span
      className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border"
      style={{
        background: `${color}1f`,
        borderColor: `${color}45`,
        color: isOk || isWarn ? "#f4f4f5" : "#d4d4d8",
      }}
    >
      <span
        className="w-1.5 h-1.5 rounded-full shrink-0"
        style={{ backgroundColor: color, boxShadow: `0 0 8px ${color}` }}
      />
      {label}
    </span>
  );
}

export function GlassOrbIcon({
  children,
  accent = "#38bdf8",
}: {
  children: React.ReactNode;
  accent?: string;
}) {
  return (
    <div
      className="w-9 h-9 rounded-full flex items-center justify-center shrink-0 border"
      style={{
        background: `linear-gradient(145deg, ${accent}38, ${accent}12)`,
        borderColor: `${accent}48`,
        color: accent,
        boxShadow: "inset 0 1px 0 rgba(255,255,255,0.22)",
      }}
    >
      {children}
    </div>
  );
}

export function MiniSparkline({
  values,
  color,
  id,
}: {
  values: number[];
  color: string;
  id: string;
}) {
  const safe = values.length > 1 ? values : [10, 10];
  const w = 136;
  const h = 34;
  const min = Math.min(...safe) * 0.88;
  const max = Math.max(...safe, min + 1) * 1.06;
  const pts = safe.map((v, i) => [
    (i / (safe.length - 1)) * w,
    h - 3 - ((v - min) / (max - min)) * (h - 6),
  ]);
  const line = pts
    .map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`)
    .join(" ");
  const area = `${line} L${w},${h} L0,${h} Z`;

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-9 overflow-visible">
      <defs>
        <linearGradient id={`sp-${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity={0.34} />
          <stop offset="100%" stopColor={color} stopOpacity={0} />
        </linearGradient>
      </defs>
      <path d={area} fill={`url(#sp-${id})`} />
      <path
        d={line}
        fill="none"
        stroke={color}
        strokeWidth={1.8}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
