import { api } from "../api.js";
import { state, refresh } from "../store.js";
import { $, toast, confirmModal, busy } from "../dom.js";
import { esc, isNum } from "../format.js";

let lights = null;            // última resposta de /api/lights
const feedback = new Map();   // id -> {kind:'ok'|'err'|'busy', text}
let features = {};

export async function load() {
  const [l, c] = await Promise.all([api.get("/api/lights"), api.get("/api/config")]);
  lights = l.ok ? l.data : { estado: "ERRO", luzes: [], motivo: l.error };
  features = (c.data && c.data.recursos) || {};
  render();
}

function lightTile(l) {
  const fb = feedback.get(l.id);
  const off = l.estado === "OFFLINE";
  const on = l.estado === "ON";
  const cls = fb && fb.kind === "ok" ? "ok" : fb && fb.kind === "err" ? "err" : "";
  const label = fb && fb.kind === "busy" ? "Enviando…" : on ? "Desligar" : "Ligar";
  return `<div class="light ${on ? "on" : ""} ${off ? "off-line" : ""}" data-light="${esc(l.id)}">
    <div class="row"><div class="grow"><div class="name">${esc(l.name)}</div><div class="sub">${esc(l.driver)}${isNum(l.ms) ? ` · ${l.ms} ms` : ""}</div></div>
      <span class="badge ${on ? "warn" : off ? "err" : ""}">${on ? "ligada" : off ? "offline" : "apagada"}</span></div>
    ${off ? `<div class="err-text">${esc(l.motivo || "sem resposta")}</div>` : ""}
    ${isNum(l.brilho) && !off ? `<input type="range" min="1" max="100" value="${l.brilho}" data-bright="${esc(l.id)}" aria-label="Brilho de ${esc(l.name)}">` : ""}
    <div class="row"><button class="btn ${cls} grow ${fb && fb.kind === "busy" ? "busy" : ""}" data-act="light-toggle" data-id="${esc(l.id)}" ${off ? "disabled" : ""}>${label}</button>
      <button class="btn ghost sm" data-act="light-test" data-id="${esc(l.id)}">Testar</button></div>
    ${fb && fb.kind !== "busy" ? `<div class="${fb.kind === "ok" ? "sub" : "err-text"}">${fb.kind === "ok" ? "✓ " : "✗ "}${esc(fb.text)}</div>` : ""}</div>`;
}

function render() {
  const root = $("#v-casa");
  if (!root) return;
  const ls = (lights && lights.luzes) || [];
  const lightsHtml = !lights ? `<div class="empty">Carregando…</div>`
    : lights.estado !== "OK" ? `<div class="empty"><b>Luzes não configuradas</b>${esc(lights.motivo || "")}<br>Admin → Diagnóstico mostra o detalhe.</div>`
    : `<div class="lights">${ls.map(lightTile).join("")}</div>
       <div class="actions" style="margin-top:12px"><button class="btn" data-act="lights-all" data-on="1">Ligar todas</button><button class="btn" data-act="lights-all" data-on="0">Apagar todas</button><button class="btn ghost" data-act="light-test" data-id="all">Testar conexão de todas</button></div>`;
  const q = [
    `<button class="btn primary" data-act="post" data-path="/rotina/cheguei" data-ok="Rotina “Cheguei” executada">Cheguei</button>`,
    `<button class="btn" data-act="post" data-path="/api/presence/away" data-ok="Marcado como ausente">Saí</button>`,
    `<button class="btn ghost" data-act="post" data-path="/api/presence/reset" data-ok="Presença resetada" data-confirm="Resetar a presença? O estado volta ao inicial.">Reset</button>`,
  ];
  const proto = [["trabalho", "Modo trabalho"], ["bancada", "Bancada"], ["boa-noite", "Boa noite"]].map(([k, n]) =>
    `<button class="btn" data-act="post" data-path="/api/protocolos/${k}" data-ok="${n} executado" ${k === "boa-noite" ? `data-body='{"confirm":true}' data-confirm="Executar “Boa noite”? Isso pode desligar dispositivos."` : ""}>${n}</button>`);
  const extra = [];
  if (features.pc_wol || features.pc_ssh) extra.push(`<button class="btn" data-act="post" data-path="/api/pc/wake" data-ok="Pacote de ligar enviado ao PC">Ligar PC</button>`);
  if (features.pc_ssh) extra.push(`<button class="btn danger" data-act="post" data-path="/api/pc/shutdown" data-body='{"confirm":true}' data-confirm="Desligar o PC agora?" data-danger="1" data-ok="Desligamento enviado">Desligar PC</button>`);
  if (features.ps5_wake) extra.push(`<button class="btn" data-act="post" data-path="/api/ps5/wake" data-ok="PS5 acordado">Acordar PS5</button>`);
  if (features.tablet_adb) extra.push(`<button class="btn" data-act="post" data-path="/api/tablet/tela" data-body='{"acao":"off"}' data-ok="Tela apagada">Apagar tela</button><button class="btn" data-act="post" data-path="/api/tablet/tela" data-body='{"acao":"on"}' data-ok="Tela acesa">Acender tela</button>`);
  if (features.octoprint) extra.push(`<button class="btn" data-act="post" data-path="/api/octoprint/command" data-body='{"cmd":"pause"}' data-ok="Pausa enviada">Pausar impressão</button><button class="btn danger" data-act="post" data-path="/api/octoprint/command" data-body='{"cmd":"cancel","confirm":true}' data-confirm="Cancelar a impressão em andamento?" data-danger="1" data-ok="Cancelamento enviado">Cancelar impressão</button>`);
  root.innerHTML = `<div class="section-title">Luzes<span class="grow"></span></div>${lightsHtml}
    <div class="section-title">Ações rápidas</div><div class="actions">${q.join("")}</div>
    <div class="section-title">Rotinas</div><div class="actions">${proto.join("")}</div>
    ${extra.length ? `<div class="section-title">Dispositivos</div><div class="actions">${extra.join("")}</div>` : ""}`;
}

async function lightCall(id, btn, call) {
  feedback.set(id, { kind: "busy" });
  render();
  const r = await call();
  const d = r.data || {};
  if (r.ok && d.confirmado !== false) feedback.set(id, { kind: "ok", text: `confirmado pelo aparelho em ${d.ms ?? r.ms} ms` });
  else feedback.set(id, { kind: "err", text: (d.erro && (d.erro.msg || d.erro)) || r.error });
  await load();
  refresh(true);
  setTimeout(() => { feedback.delete(id); render(); }, 6000);
}

export async function onAction(act, el) {
  const id = el.dataset.id;
  if (act === "light-toggle") {
    const l = lights.luzes.find((x) => x.id === id);
    return lightCall(id, el, () => api.post("/api/lights/toggle", { id, on: l.estado !== "ON" }, { timeout: 12000 }));
  }
  if (act === "lights-all") {
    return lightCall("all", el, () => api.post("/api/lights/toggle", { id: "all", on: el.dataset.on === "1" }, { timeout: 15000 }));
  }
  if (act === "light-test") {
    const r = await busy(el, api.post("/api/lights/test", { id }, { timeout: 15000 }));
    const d = r.data || {};
    if (!d.luzes) return toast(r.error || d.erro || "teste falhou", "err");
    const msg = d.luzes.map((x) => `${x.name}: ${x.status === "ok" ? `ok · ${x.latencia_ms} ms` : x.erro}`).join(" | ") || d.erro;
    toast(msg, d.status === "ok" ? "ok" : "err");
    return;
  }
  if (act === "post") {
    if (el.dataset.confirm && !(await confirmModal({ title: "Confirmar", text: el.dataset.confirm, okLabel: "Executar", danger: !!el.dataset.danger }))) return;
    const r = await busy(el, api.post(el.dataset.path, el.dataset.body ? JSON.parse(el.dataset.body) : {}, { timeout: 20000 }));
    toast(r.ok ? el.dataset.ok || "Feito" : `Falhou: ${r.error}`, r.ok ? "ok" : "err");
    refresh(true);
  }
}
export const _state = state;
