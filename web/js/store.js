// Estado de conexão + polling do /api/hud. Pausa com a aba oculta, recua (backoff) em falha e nunca esconde que os dados ficaram velhos.
import { api } from "./api.js";

export const state = { hud: null, local: {}, ok: false, auth: true, ms: null, error: null, lastOk: 0, fails: 0 };
const subs = new Set();
export const subscribe = (fn) => { subs.add(fn); return () => subs.delete(fn); };
const emit = () => subs.forEach((f) => { try { f(state); } catch (e) { console.error(e); } });

export const isHub = () => !!state.hud && state.hud.modo === "hub";
export const HUB_NOTICE = `<div class="empty"><b>Disponível só com a Raspberry Pi</b>Você está conectado ao hub de telemetria, que mostra apenas PC e Notebook na Visão Geral.</div>`;

export const STALE_MS = 15000;
export const isStale = (s = state, now = Date.now()) => !s.lastOk || now - s.lastOk > STALE_MS;
export const nextDelay = (fails, base = 4000) => Math.min(30000, base * 2 ** Math.min(fails, 3));

let timer = null, inflight = false;

export async function refresh(fresh = false) {
  if (inflight) return;
  inflight = true;
  const r = await api.get(`/api/hud${fresh ? "?fresh=1" : ""}`, { timeout: 7000 });
  inflight = false;
  state.ms = r.ms;
  if (r.ok && r.data && r.data.modulos) {
    Object.assign(state, { hud: r.data, ok: true, auth: true, error: null, lastOk: Date.now(), fails: 0 });
  } else {
    state.ok = false; state.fails++; state.error = r.error || "resposta inválida da Pi";
    if (r.status === 401) state.auth = false;
  }
  emit();
}

export function start() {
  stop();
  const loop = async () => {
    if (!document.hidden) await refresh();
    timer = setTimeout(loop, nextDelay(state.fails));
  };
  loop();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
}
export function stop() { clearTimeout(timer); timer = null; }

/** Bateria do PRÓPRIO tablet: fonte local real (Battery API). Sem suporte → não existe card. */
export async function watchTabletBattery() {
  if (!navigator.getBattery) return;
  try {
    const b = await navigator.getBattery();
    const upd = () => { state.local.tablet = { visivel: true, estado: "online", dados: { percent: Math.round(b.level * 100), carregando: b.charging } }; emit(); };
    ["levelchange", "chargingchange"].forEach((e) => b.addEventListener(e, upd));
    upd();
  } catch { /* sem permissão: sem card */ }
}
