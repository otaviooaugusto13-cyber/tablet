// Funções puras de formatação (sem DOM) — testadas em tests/format.test.js
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const isNum = (v) => typeof v === "number" && Number.isFinite(v);
export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/** Número ou "—" quando o dado NÃO existe (nunca 0 inventado). */
export function num(v, digits = 0, unit = "") {
  return isNum(v) ? `${v.toFixed(digits).replace(".", ",")}${unit}` : "—";
}
export const pct = (v) => num(v, 0, "%");

export function level(v, warn = 75, crit = 90) {
  if (!isNum(v)) return "";
  return v >= crit ? "crit" : v >= warn ? "warn" : "";
}

export function duration(sec) {
  if (!isNum(sec) || sec < 0) return "—";
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${String(m).padStart(2, "0")}min`;
  if (m) return `${m}min`;
  return `${Math.floor(sec)}s`;
}

/** "há 5 s", "há 3 min"… a partir de segundos de idade. */
export function ago(sec) {
  if (!isNum(sec)) return "—";
  if (sec < 5) return "agora";
  if (sec < 60) return `há ${Math.round(sec)} s`;
  if (sec < 3600) return `há ${Math.round(sec / 60)} min`;
  if (sec < 86400) return `há ${Math.round(sec / 3600)} h`;
  return `há ${Math.round(sec / 86400)} d`;
}

/** bits/s → "12,3 Mb/s" */
export function bps(v) {
  if (!isNum(v)) return "—";
  if (v >= 1e9) return `${(v / 1e9).toFixed(1).replace(".", ",")} Gb/s`;
  if (v >= 1e6) return `${(v / 1e6).toFixed(1).replace(".", ",")} Mb/s`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(0)} kb/s`;
  return `${Math.round(v)} b/s`;
}

export const clock = (d) => d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
export const dateLong = (d) => d.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" });
export const hms = (ts) => new Date(ts * 1000).toLocaleTimeString("pt-BR", { hour12: false });

export const PRESENCE_LABEL = {
  EM_CASA: "Em casa", AUSENTE: "Ausente", AGUARDANDO_PORTA: "Aguardando a porta", CHEGANDO: "Chegando",
};
export const presenceLabel = (s) => PRESENCE_LABEL[s] || String(s || "—").replaceAll("_", " ").toLowerCase();
