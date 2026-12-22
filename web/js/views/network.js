import { api } from "../api.js";
import { $, toast, busy } from "../dom.js";
import { esc, isNum, num } from "../format.js";
import { state, refresh } from "../store.js";

const S = { info: null, scan: null, games: null, alerts: null, pihole: null, tool: null };

export async function load() {
  const [i, g, a, p] = await Promise.all([api.get("/api/network/info"), api.get("/api/nettools/games"), api.get("/api/security/alerts"), api.get("/api/pihole/status")]);
  Object.assign(S, { info: i, games: g, alerts: a, pihole: p });
  render();
}

function infoCard() {
  const r = S.info;
  if (!r) return "";
  if (!r.ok && !r.data) return `<div class="card"><h2>Rede da Pi</h2><div class="err-text">${esc(r.error)}</div></div>`;
  const d = r.data;
  if (!d.lan) return `<div class="card"><h2>Rede da Pi</h2><div class="err-text">${esc(d.erro || "sem interface ativa")}</div></div>`;
  return `<div class="card"><h2>Rede da Pi</h2><dl class="kv">
    <dt>IP da LAN</dt><dd class="mono">${esc(d.lan.ip)}</dd><dt>Interface</dt><dd>${esc(d.lan.iface)}</dd><dt>Sub-rede</dt><dd>${esc(d.lan.cidr)}</dd>
    <dt>Gateway</dt><dd>${d.gateway ? `${esc(d.gateway.ip)}${isNum(d.gateway.ping_ms) ? ` · ${d.gateway.ping_ms} ms` : ""}` : "não detectado"}</dd>
    <dt>Tailscale</dt><dd>${d.tailscale ? esc(d.tailscale.ip) : "não ativo"}</dd></dl></div>`;
}

function scanCard() {
  const s = S.scan;
  let body = `<div class="sub">Dispositivos que respondem na sua sub-rede agora.</div>`;
  if (s && s.error) body = `<div class="err-text">${esc(s.error)}</div>`;
  else if (s && s.data) {
    const rows = (s.data.hosts || []).map((h) => `<tr><td class="mono">${esc(h.ip)}</td><td class="mono">${esc(h.mac || "—")}</td><td>${esc(h.hostname || "—")}</td><td>${isNum(h.ms) ? `${num(h.ms, 0)} ms` : "—"}</td><td>${esc(h.papel || "")}</td></tr>`).join("");
    body = `<div class="sub">${esc(s.data.rede)} · ${s.data.hosts.length} ativo(s) de ${s.data.analisados} · ${s.data.segundos}s</div>
      <div class="table-wrap"><table><thead><tr><th>IP</th><th>MAC</th><th>Hostname</th><th>Resposta</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }
  return `<div class="card" style="grid-column:1/-1"><h2>Dispositivos na rede<span class="grow"></span><button class="btn primary sm" data-act="net-scan">Varrer agora</button></h2>${body}</div>`;
}

function gamesCard() {
  const g = S.games;
  if (!g || !g.data) return "";
  const rows = (g.data.itens || []).map((i) => `<div class="item"><div class="grow"><div class="title">${esc(i.nome)}</div><div class="sub">${esc(i.host)}${isNum(i.perda) && i.perda ? ` · perda ${i.perda}%` : ""}</div></div>${isNum(i.ms) ? `<b>${i.ms} ms</b>` : `<span class="err-text">sem resposta</span>`}</div>`).join("");
  return `<div class="card"><h2>Latência de jogos</h2><div class="list">${rows || `<div class="sub">nenhum alvo configurado</div>`}</div><div class="sub">${esc(g.data.nota || "")}</div></div>`;
}

function piholeCard() {
  const p = S.pihole;
  if (!p || !p.data) return "";
  const d = p.data;
  if (d.estado && d.estado !== "OK" && !d.bloqueio) return `<div class="card"><h2>Pi-hole</h2><div class="sub">${esc(d.motivo || "não configurado")}</div></div>`;
  const on = d.bloqueio === "enabled";
  return `<div class="card"><h2>Pi-hole<span class="grow"></span><span class="badge ${on ? "ok" : "warn"}">${on ? "bloqueando" : "pausado"}</span></h2>
    <div class="actions"><button class="btn" data-act="net-post" data-path="/api/pihole/pause" data-ok="Pi-hole pausado por 5 min">Pausar 5 min</button><button class="btn" data-act="net-post" data-path="/api/pihole/resume" data-ok="Pi-hole reativado">Reativar</button></div></div>`;
}

function alertsCard() {
  const a = S.alerts && S.alerts.data;
  if (!a) return "";
  const items = (a.alertas || []).filter((x) => !x.acked);
  const rows = items.map((x) => `<div class="item"><div class="grow"><div class="title">${esc(x.kind)}${x.count > 1 ? ` ×${x.count}` : ""}</div><div class="sub">${esc(x.src_ip || "")}${x.port ? `:${esc(x.port)}` : ""} ${esc(x.detail || "")}</div></div></div>`).join("");
  return `<div class="card"><h2>Segurança<span class="grow"></span>${items.length ? `<button class="btn sm" data-act="net-post" data-path="/api/security/alerts/ack" data-body="{}" data-ok="Alertas reconhecidos">Reconhecer</button>` : ""}</h2>
    <div class="list">${rows || `<div class="sub">sem alertas pendentes</div>`}</div></div>`;
}

function toolsCard() {
  const t = S.tool;
  return `<div class="card" style="grid-column:1/-1"><h2>Ferramentas</h2><div class="row wrap">
    <select class="input" id="tool-name" style="max-width:180px"><option value="ping">ping</option><option value="traceroute">traceroute</option><option value="nslookup">nslookup</option><option value="whois">whois</option><option value="portas">portas</option></select>
    <input class="input" id="tool-target" placeholder="host ou IP" style="max-width:280px" autocapitalize="off"><button class="btn primary" data-act="net-tool">Executar</button></div>
    ${t ? `<pre class="out">${esc(t.erro || t.saida || JSON.stringify(t, null, 2))}</pre>` : ""}</div>`;
}

function render() {
  const root = $("#v-rede");
  if (!root) return;
  const keep = { n: $("#tool-name") && $("#tool-name").value, t: $("#tool-target") && $("#tool-target").value };
  root.innerHTML = `<div class="grid">${infoCard()}${piholeCard()}${gamesCard()}${alertsCard()}${scanCard()}${toolsCard()}</div>`;
  if (keep.n) { $("#tool-name").value = keep.n; $("#tool-target").value = keep.t; }
}

export async function onAction(act, el) {
  if (act === "net-scan") {
    const r = await busy(el, api.post("/api/nettools/scan", {}, { timeout: 60000 }));
    S.scan = r.data && r.data.hosts ? { data: r.data } : { error: r.error || (r.data && r.data.erro) };
    render();
  } else if (act === "net-post") {
    const r = await busy(el, api.post(el.dataset.path, {}));
    toast(r.ok ? el.dataset.ok : `Falhou: ${r.error}`, r.ok ? "ok" : "err");
    load(); refresh(true);
  } else if (act === "net-tool") {
    const r = await busy(el, api.post("/api/nettools/run", { ferramenta: $("#tool-name").value, alvo: $("#tool-target").value.trim() }, { timeout: 60000 }));
    S.tool = r.data || { erro: r.error };
    render();
  }
}
export const _state = state;
