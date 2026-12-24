import { api, conn, latencyTest } from "../api.js";
import { $, $$, toast, confirmModal, busy } from "../dom.js";
import { esc, isNum, hms } from "../format.js";
import * as theme from "../theme.js";
import { state, refresh, isHub, HUB_NOTICE } from "../store.js";
import { hiddenModules, TITLES } from "../layout.js";

export const ctl = { prefs: theme.load(), sub: "conexao", onTheme: () => {} };
const S = { diag: null, avisos: [], settings: null, meta: null, logs: [], filtro: "todos", lat: null, testing: new Set(), logTimer: null };
const TEST_LABELS = { pc: "PC", notebook: "Notebook", luzes: "Luzes", porta: "Sensor de porta", celular: "Ping do celular", voicemonkey: "Voice Monkey", hub: "Hub", pihole: "Pi-hole", impressora: "Impressora", perifericos: "Periféricos", obs: "OBS", tablet_adb: "ADB do tablet", ps5: "PS5", switch: "Switch" };
const SUBS = [["conexao", "Conexão"], ["diag", "Diagnóstico"], ["exibicao", "Exibição"], ["logs", "Logs"], ["aparencia", "Aparência"]];

export async function show(sub) {
  if (sub) ctl.sub = sub;
  clearInterval(S.logTimer);
  render();
  if (isHub()) return;                       // /api/admin/* só existe na Pi
  if (ctl.sub === "diag" && !S.diag) await runAll();
  if (ctl.sub === "exibicao") await loadSettings();
  if (ctl.sub === "logs") { await loadLogs(); S.logTimer = setInterval(() => { if (!document.hidden) loadLogs(); }, 5000); }
}
export const leave = () => clearInterval(S.logTimer);

const badge = (st) => ({ ok: ["ok", "ok"], error: ["err", "erro"], unconfigured: ["", "não configurado"] }[st] || ["", st]);

function pConn() {
  const l = S.lat;
  return `<div class="card"><h2>Conexão com a Pi</h2><div class="form-grid">
    <label class="field">URL da API<input class="input" id="f-base" value="${esc(conn.base)}" placeholder="http://192.168.3.x:8080" autocapitalize="off" autocomplete="off"><span class="hint">Vazio = mesmo endereço desta página.</span></label>
    <label class="field">Token<input class="input" id="f-token" type="password" value="${esc(conn.token)}" autocomplete="off" autocapitalize="off"><span class="hint">Fica só neste aparelho (localStorage).</span></label></div>
    <div class="actions"><button class="btn primary" data-act="conn-save">Salvar e reconectar</button><button class="btn" data-act="conn-test">Testar latência</button><button class="btn ghost" data-act="conn-logout">Sair (apagar token)</button></div>
    ${l ? `<dl class="kv"><dt>Enviados / recebidos</dt><dd>${l.enviados} / ${l.recebidos} (perda ${l.perda_pct}%)</dd><dt>Latência</dt><dd>${l.media == null ? "—" : `${l.min} / ${l.media} / ${l.max} ms (mín/méd/máx)`}</dd>
      <dt>Token</dt><dd>${l.token && l.token.ok ? '<span class="badge ok">aceito</span>' : `<span class="err-text">${esc((l.token && l.token.erro) || "não verificado")}</span>`}</dd></dl>${l.erro ? `<div class="err-text">${esc(l.erro)}</div>` : ""}` : ""}
    <div class="sub">Estado atual: ${state.ok ? `conectado · ${state.ms} ms` : `<span class="err-text">${esc(state.error || "sem dados")}</span>`}</div></div>`;
}

function pDiag() {
  const mods = S.diag || [];
  const hid = state.hud ? hiddenModules(state.hud, state.local) : [];
  const warn = S.avisos.map((a) => `<div class="banner warn">${esc(a.mensagem)}</div>`).join("");
  const rows = mods.map((m) => {
    const [k, t] = badge(m.status);
    const busyNow = S.testing.has(m.id);
    return `<div class="item"><div class="grow"><div class="title">${esc(TEST_LABELS[m.id] || m.nome)} <span class="badge ${k}">${t}</span>${isNum(m.latencia_ms) ? ` <span class="badge blue">${m.latencia_ms} ms</span>` : ""}</div>
      <div class="sub">${m.erro ? `<span class="${m.status === "error" ? "err-text" : ""}">${esc(m.erro)}</span>` : esc(m.detalhe || "")} · ${hms(m.ts)}</div></div>
      ${m.id === "voicemonkey" ? `<button class="btn sm ghost" data-act="diag-test" data-id="${m.id}" data-speak="1">Testar com voz</button>` : ""}
      <button class="btn sm ${busyNow ? "busy" : ""}" data-act="diag-test" data-id="${m.id}">Testar agora</button></div>`;
  }).join("");
  return `${warn}<div class="card"><h2>Módulos<span class="grow"></span><button class="btn primary sm" data-act="diag-all">Testar todos</button></h2><div class="list">${rows || '<div class="sub">carregando…</div>'}</div></div>
    <div class="card" style="margin-top:14px"><h2>Fora do painel principal</h2><div class="list">${hid.map((h) => `<div class="item"><div class="grow"><div class="title">${esc(h.titulo)}</div><div class="sub">${esc(h.motivo)}</div></div><span class="badge ${h.estado === "error" ? "err" : ""}">${esc(h.estado)}</span></div>`).join("") || '<div class="sub">todos os módulos estão no painel</div>'}</div></div>`;
}

const NUM = [["pc_stale_s", "PC sem telemetria após (s)"], ["absence_timeout_min", "Ausência por falta de ping (min)"], ["stale_timeout_min", "Fallback sem nenhum ping (min, 0 = desliga)"], ["door_window_min", "Janela da porta (min)"], ["door_buffer_s", "Buffer da porta (s)"],
  ["alert_cpu_temp", "Alerta: temp. CPU (°C)"], ["alert_gpu_temp", "Alerta: temp. GPU (°C)"], ["alert_ram", "Alerta: RAM (%)"], ["alert_disk", "Alerta: disco (%)"], ["alert_pi_temp", "Alerta: temp. Pi (°C)"]];
function pSettings() {
  const v = S.settings;
  if (!v) return `<div class="empty">Carregando…</div>`;
  const m = S.meta || {};
  const hint = (k) => (m[k] ? `${m[k].min}–${m[k].max} · padrão ${m[k].padrao}` : "");
  const mods = Object.keys(v.modules).map((k) => `<label class="switch"><input type="checkbox" data-mod="${k}" ${v.modules[k] ? "checked" : ""}>${esc(TITLES[k] || k)}</label>`).join("");
  return `<div class="card"><h2>Nomes</h2><div class="form-grid">${[["pc_name", "PC"], ["notebook_name", "Notebook"], ["printer_name", "Impressora"]].map(([k, l]) => `<label class="field">${l}<input class="input" data-set="${k}" value="${esc(v[k])}"></label>`).join("")}
    <label class="field">URL da Pi<input class="input" data-set="pi_url" value="${esc(v.pi_url || "")}" autocapitalize="off"></label></div></div>
    <div class="card" style="margin-top:14px"><h2>Tempos e limites</h2><div class="form-grid">${NUM.map(([k, l]) => `<label class="field">${l}<input class="input" type="number" inputmode="numeric" data-set="${k}" value="${esc(v[k])}"><span class="hint">${hint(k)}</span></label>`).join("")}</div></div>
    <div class="card" style="margin-top:14px"><h2>Tema padrão do servidor</h2><div class="seg" role="group">${["dark", "light"].map((t) => `<button data-act="set-theme-default" data-t="${t}" aria-pressed="${v.theme_default === t}">${t === "dark" ? "Escuro" : "Claro"}</button>`).join("")}</div></div>
    <div class="card" style="margin-top:14px"><h2>Módulos exibidos</h2><div class="form-grid">${mods}</div><div class="sub">Desativar tira o card do painel; ele continua aparecendo no Diagnóstico.</div></div>
    <div class="actions" style="margin-top:14px"><button class="btn primary" data-act="settings-save">Salvar</button><button class="btn ghost" data-act="settings-reset">Restaurar padrões</button></div>`;
}

function pLogs() {
  const f = ["todos", "erro", "presenca", "luzes", "rede", "servicos", "sistema"];
  const lab = { todos: "Todos", erro: "Erros", presenca: "Presença", luzes: "Luzes", rede: "Rede", servicos: "Serviços", sistema: "Sistema" };
  return `<div class="card"><h2>Últimos eventos reais<span class="grow"></span><button class="btn sm danger" data-act="logs-clear">Limpar</button></h2>
    <div class="chips" style="margin-bottom:10px">${f.map((x) => `<button class="chip" data-act="logs-filter" data-f="${x}" aria-pressed="${S.filtro === x}">${lab[x]}</button>`).join("")}</div>
    <div class="log" id="logbox">${logLines()}</div></div>`;
}
const logLines = () => S.logs.map((e) => `<div class="${esc(e.nivel)}"><span class="t">${hms(e.ts)}</span><span class="c">${esc(e.canal)}</span><span class="m">${esc(e.msg)}</span></div>`).join("") || '<div><span></span><span></span><span class="m muted">nenhum evento</span></div>';

function pLook() {
  const p = ctl.prefs, set = (k, items) => `<div class="seg" role="group">${items.map(([val, l]) => `<button data-act="pref" data-k="${k}" data-v="${val}" aria-pressed="${String(p[k] ?? "") === String(val) || (k === "theme" && !p.theme && val === "auto")}">${l}</button>`).join("")}</div>`;
  return `<div class="card"><h2>Aparência deste aparelho</h2><div class="form-grid">
    <div class="field">Tema${set("theme", [["auto", "Padrão"], ["dark", "Escuro"], ["light", "Claro"]])}</div>
    <div class="field">Escala${set("scale", [["small", "P"], ["normal", "M"], ["large", "G"], ["xlarge", "GG"]])}</div>
    <div class="field">Densidade${set("density", [["comfortable", "Confortável"], ["compact", "Compacta"]])}</div>
    <div class="field">Efeitos${set("fx", [["glass", "Vidro"], ["lite", "Leve"]])}<span class="hint">“Leve” desliga o blur (tablets mais fracos).</span></div></div></div>`;
}

function hubHidden() {
  const rows = hiddenModules(state.hud, state.local).map((h) => `<div class="item"><div class="grow"><div class="title">${esc(h.titulo)}</div><div class="sub">${esc(h.motivo)}</div></div></div>`).join("");
  return rows ? `<div class="card"><h2>Fora do painel principal</h2><div class="list">${rows}</div></div>` : "";
}

export function render() {
  const root = $("#v-admin");
  if (!root) return;
  const piOnly = isHub() && ["diag", "exibicao", "logs"].includes(ctl.sub);
  const body = piOnly ? HUB_NOTICE + (ctl.sub === "diag" ? hubHidden() : "") : { conexao: pConn, diag: pDiag, exibicao: pSettings, logs: pLogs, aparencia: pLook }[ctl.sub]();
  root.innerHTML = `<div class="tabs-sub">${SUBS.map(([k, l]) => `<button class="chip" data-act="admin-sub" data-sub="${k}" aria-pressed="${ctl.sub === k}">${l}</button>`).join("")}</div>${body}`;
}

async function runAll() { const r = await api.get("/api/admin/diagnostics", { timeout: 40000 }); if (r.ok) { S.diag = r.data.modulos; S.avisos = r.data.avisos || []; } else toast(r.error, "err"); render(); }
async function loadSettings() { const r = await api.get("/api/admin/settings"); if (r.ok) { S.settings = r.data.valores; S.meta = r.data.limites; } else toast(r.error, "err"); render(); }
async function loadLogs() { const r = await api.get(`/api/admin/logs?filtro=${S.filtro}&limite=50`); if (!r.ok) return toast(r.error, "err"); S.logs = r.data.eventos; if (ctl.sub === "logs") { const b = $("#logbox"); if (b) b.innerHTML = logLines(); else render(); } }

export async function onAction(act, el) {
  if (act === "admin-sub") return show(el.dataset.sub);
  if (act === "conn-save") { conn.save($("#f-base").value, $("#f-token").value); toast("Salvo. Reconectando…", "ok"); ctl.onTheme("reconnect"); return; }
  if (act === "conn-test") { S.lat = await busy(el, latencyTest(5)); return render(); }
  if (act === "conn-logout") { conn.clear(); ctl.onTheme("logout"); return; }
  if (act === "diag-all") { await busy(el, runAll()); return; }
  if (act === "diag-test") {
    const id = el.dataset.id; S.testing.add(id); render();
    const r = await api.post(`/api/admin/test/${id}`, el.dataset.speak ? { speak: true } : {}, { timeout: 30000 });
    S.testing.delete(id);
    const res = r.data && r.data.status ? r.data : { id, nome: id, status: "error", erro: r.error, latencia_ms: null, ts: Date.now() / 1000 };
    S.diag = (S.diag || []).map((m) => (m.id === id ? res : m));
    return render();
  }
  if (act === "set-theme-default") { S.settings.theme_default = el.dataset.t; return render(); }
  if (act === "settings-save") {
    const out = { modules: {} };
    $$("[data-set]").forEach((i) => { out[i.dataset.set] = i.type === "number" ? (i.value === "" ? NaN : Number(i.value)) : i.value; });
    $$("[data-mod]").forEach((i) => { out.modules[i.dataset.mod] = i.checked; });
    out.theme_default = S.settings.theme_default;
    if (Object.values(out).some((x) => typeof x === "number" && Number.isNaN(x))) return toast("Preencha todos os números", "err");
    const r = await busy(el, api.put("/api/admin/settings", out));
    if (!r.ok) return toast(`Não salvou: ${r.error}`, "err");
    S.settings = r.data.valores; toast("Configurações salvas", "ok"); refresh(true); ctl.onTheme("server"); return render();
  }
  if (act === "settings-reset") {
    if (!(await confirmModal({ title: "Restaurar padrões", text: "Descarta todas as configurações salvas no Admin e volta ao que está no .env.", danger: true, okLabel: "Restaurar" }))) return;
    const r = await api.post("/api/admin/settings/reset");
    if (r.ok) { S.settings = r.data.valores; toast("Padrões restaurados", "ok"); refresh(true); render(); } else toast(r.error, "err"); return;
  }
  if (act === "logs-filter") { S.filtro = el.dataset.f; render(); return loadLogs(); }
  if (act === "logs-clear") {
    if (!(await confirmModal({ title: "Limpar logs", text: "Apaga os eventos guardados na Pi (memória e arquivo).", danger: true, okLabel: "Limpar" }))) return;
    const r = await api.del("/api/admin/logs"); toast(r.ok ? `${r.data.removidos} evento(s) removido(s)` : r.error, r.ok ? "ok" : "err"); return loadLogs();
  }
  if (act === "pref") {
    const k = el.dataset.k; let v = el.dataset.v;
    if (k === "theme" && v === "auto") v = null;
    ctl.prefs = { ...ctl.prefs, [k]: v }; theme.save(ctl.prefs); ctl.onTheme("prefs"); render();
  }
}
