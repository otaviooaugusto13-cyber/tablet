// Cliente da API da Pi. NUNCA lança: devolve {ok, status, data, ms, error} com o erro REAL (rede, 401, 503…).
const LS = { base: "cc.api.base", token: "cc.api.token" };
const read = (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } };
const write = (k, v) => { try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch { /* storage bloqueado */ } };

/** "host.com" vira "https://host.com" (sem esquema o fetch cairia no próprio site); remove /api... colado no fim. */
export function normalizeBase(v) {
  let s = (v || "").trim().replace(/\/+$/, "").replace(/\/api(\/v1)?(\/health)?$/i, "");
  if (s && !/^https?:\/\//i.test(s)) s = (/^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|[^/:]+\.local\b)/i.test(s) ? "http://" : "https://") + s;
  return s;
}

export const conn = {
  get saved() { return normalizeBase(read(LS.base)); },
  get base() { return (this.saved || (typeof location !== "undefined" && location.protocol.startsWith("http") ? location.origin : "")).replace(/\/+$/, ""); },
  get token() { return read(LS.token); },
  save(base, token) { write(LS.base, normalizeBase(base)); write(LS.token, (token || "").trim()); },
  clear() { write(LS.token, ""); },
};

export function describeHttp(status, data) {
  const msg = data && (data.erro || data.error || data.detalhe);
  if (status === 0) return msg || "sem conexão com o servidor";
  if (status === 401) return "token recusado (401) — confira em Admin → Conexão";
  if (status === 403) return "este token não tem permissão para isso (403)";
  return msg ? String(msg) : `HTTP ${status}`;
}

export async function request(method, path, body, { timeout = 8000, fetchImpl = globalThis.fetch } = {}) {
  const t0 = (globalThis.performance || Date).now();
  const ctl = typeof AbortController !== "undefined" ? new AbortController() : null;
  const timer = ctl && setTimeout(() => ctl.abort(), timeout);
  try {
    const r = await fetchImpl(conn.base + path, {
      method, signal: ctl && ctl.signal, cache: "no-store",
      headers: { ...(conn.token ? { Authorization: `Bearer ${conn.token}` } : {}), ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    let data = null;
    try { data = await r.json(); } catch { /* corpo não-JSON */ }
    const ms = Math.round((globalThis.performance || Date).now() - t0);
    return { ok: r.ok && !(data && data.ok === false), status: r.status, data, ms, error: r.ok && !(data && data.ok === false) ? null : describeHttp(r.status, data) };
  } catch (e) {
    const ms = Math.round((globalThis.performance || Date).now() - t0);
    return { ok: false, status: 0, data: null, ms, error: e && e.name === "AbortError" ? `a Pi não respondeu em ${Math.round(timeout / 1000)} s` : "sem conexão com o servidor (rede, URL ou servidor parado)" };
  } finally { if (timer) clearTimeout(timer); }
}
export const api = {
  get: (p, o) => request("GET", p, undefined, o),
  post: (p, b = {}, o) => request("POST", p, b, o),
  put: (p, b = {}, o) => request("PUT", p, b, o),
  del: (p, o) => request("DELETE", p, undefined, o),
};

/** Mede latência N vezes em /api/health (sem auth) e confere o token em /api/pi/status. */
export async function latencyTest(n = 5, impl) {
  const samples = [];
  let lastErr = null;
  for (let i = 0; i < n; i++) {
    const r = await request("GET", "/api/health", undefined, { timeout: 4000, fetchImpl: impl });
    if (r.ok) samples.push(r.ms); else lastErr = r.error;
  }
  const auth = await request("GET", "/api/pi/status", undefined, { timeout: 6000, fetchImpl: impl });
  return stats(samples, n, lastErr, auth);
}
export function stats(samples, n, lastErr, auth) {
  const s = [...samples].sort((a, b) => a - b);
  return { enviados: n, recebidos: s.length, perda_pct: Math.round(((n - s.length) / n) * 100), min: s[0] ?? null, max: s[s.length - 1] ?? null,
    media: s.length ? Math.round(s.reduce((a, b) => a + b, 0) / s.length) : null, erro: s.length ? null : lastErr,
    token: auth ? { ok: auth.ok, erro: auth.error } : null };
}
