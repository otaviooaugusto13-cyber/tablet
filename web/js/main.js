import { conn, api } from "./api.js";
import { state, subscribe, start, refresh, isStale, isHub, HUB_NOTICE, watchTabletBattery } from "./store.js";
import * as theme from "./theme.js";
import { $, $$ } from "./dom.js";
import { clock, dateLong, esc } from "./format.js";
import * as overview from "./views/overview.js";
import * as control from "./views/control.js";
import * as network from "./views/network.js";
import * as admin from "./views/admin.js";

const TABS = { geral: "Visão Geral", casa: "Controle & Casa", rede: "Rede & Serviços", admin: "Admin" };
let tab = "geral";
let hubMode = false;

function applyTheme() { theme.apply(admin.ctl.prefs, state.hud && state.hud.tema_padrao); }

function setTab(t, sub) {
  if (!TABS[t]) t = "geral";
  if (tab === "admin" && t !== "admin") admin.leave();
  tab = t;
  $$(".tab").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === t)));
  $$(".view").forEach((v) => { v.hidden = v.id !== `v-${t}`; });
  $("#title").textContent = TABS[t];
  try { history.replaceState(null, "", `#${t}`); } catch { /* ok */ }
  if (isHub() && (t === "casa" || t === "rede")) $(`#v-${t}`).innerHTML = HUB_NOTICE;
  else if (t === "casa") control.load();
  else if (t === "rede") network.load();
  if (t === "admin") admin.show(sub);
  if (t === "geral") overview.render();
}

function status() {
  const p = $("#conn");
  const stale = isStale();
  p.className = `pill ${state.ok ? "ok" : state.hud ? "wait" : "err"}`;
  p.innerHTML = `<i></i>${state.ok ? `${isHub() ? "Hub" : "Pi"} · ${state.ms} ms` : state.hud ? "Reconectando…" : "Sem conexão"}`;
  const sb = $("#stale");
  sb.hidden = !(state.hud && stale && !state.ok);
  sb.innerHTML = `Sem resposta do servidor: os dados abaixo podem estar desatualizados. <span class="muted">${esc(state.error || "")}</span>`;
  $("#app").classList.toggle("stale", !sb.hidden);
}

function tickClock() { const d = new Date(); $("#clock").innerHTML = `${clock(d)}<small>${dateLong(d)}</small>`; }

function login() {
  const box = $("#login"), need = !conn.token || !state.auth;
  // Preenche só ao abrir: este código roda a cada polling e apagaria o que está sendo digitado.
  if (need && box.hidden) $("#l-base").value = conn.saved;
  box.hidden = !need;
}

async function onClick(e) {
  const go = e.target.closest("[data-goto]");
  if (go) return setTab(go.dataset.goto, go.dataset.sub);
  const tabBtn = e.target.closest(".tab");
  if (tabBtn) return setTab(tabBtn.dataset.tab);
  const a = e.target.closest("[data-act]");
  if (!a) return;
  const act = a.dataset.act;
  if (act === "login") {
    conn.save($("#l-base").value, $("#l-token").value);
    state.auth = true; $("#l-err").textContent = "";
    const r = await api.get("/api/pi/status");
    if (!r.ok) { $("#l-err").textContent = r.error; state.auth = r.status !== 401; if (r.status === 401) { login(); return; } }
    login(); refresh(true); return;
  }
  if (["light-toggle", "lights-all", "light-test", "post"].includes(act)) return control.onAction(act, a);
  if (act.startsWith("net-")) return network.onAction(act, a);
  return admin.onAction(act, a);
}

function onInput(e) {
  const r = e.target.closest("[data-bright]");
  if (!r) return;
  clearTimeout(r._t);
  r._t = setTimeout(async () => { const x = await api.post("/api/lights/set", { id: r.dataset.bright, brilho: Number(r.value) }, { timeout: 12000 }); if (!x.ok) { const { toast } = await import("./dom.js"); toast(`Brilho: ${(x.data && x.data.erro && x.data.erro.msg) || x.error}`, "err"); } }, 450);
}

async function boot() {
  try { (await navigator.serviceWorker?.getRegistrations?.())?.forEach((r) => r.unregister()); } catch { /* sem SW */ }
  admin.ctl.onTheme = (why) => { if (why === "reconnect" || why === "logout") { state.auth = !!conn.token; login(); refresh(true); } applyTheme(); };
  applyTheme();
  document.addEventListener("click", onClick);
  document.addEventListener("input", onInput);
  subscribe(() => {
    applyTheme(); status(); login();
    if (hubMode !== isHub()) { hubMode = isHub(); setTab(tab); }   // hub <-> Pi: redesenha a aba aberta
    if (tab === "geral") overview.render();
  });
  setInterval(() => { tickClock(); status(); }, 1000);
  tickClock();
  setTab((location.hash || "#geral").slice(1));
  start();
  watchTabletBattery();
}
boot();
