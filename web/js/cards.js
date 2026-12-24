// Cards do HUD: cada função recebe o módulo REAL do /api/hud e devolve HTML. Campo ausente = linha omitida (nunca "0" inventado).
import { esc, num, pct, level, duration, ago, bps, isNum, presenceLabel } from "./format.js";
import { SIZE, TITLES } from "./layout.js";

const head = (id, extra = "") => `<h2>${esc(TITLES[id])}<span class="grow"></span>${extra}</h2>`;
const bar = (v, cls = "") => `<div class="bar ${cls}"><i style="width:${isNum(v) ? Math.min(100, Math.max(0, v)) : 0}%"></i></div>`;
const metric = (label, v, unit, lvl = "", sub = "") =>
  `<div class="metric"><div class="label">${esc(label)}</div><div class="val">${esc(v)}<small>${esc(unit)}</small></div>${bar(parseFloat(String(v).replace(",", ".")), lvl)}${sub ? `<div class="sub">${esc(sub)}</div>` : ""}</div>`;

function machine(id, mod, lim) {
  const d = mod.dados;
  const nome = esc(mod.nome || TITLES[id]);
  const origin = `<span class="badge blue">${esc(mod.origem)}</span>`;
  const title = `<h2>${nome}<span class="grow"></span>${origin}</h2>`;
  if (mod.origem === "hub" && !d) {       // sem heartbeat recente: nunca mostrar números nem "Ligado"
    const visto = isNum(mod.ultimo_s);
    return `${title}<div class="mid">${visto ? "Offline" : "Aguardando agente"}</div><div class="sub">${visto ? `último heartbeat há ${duration(mod.ultimo_s)}` : "nenhum heartbeat recebido desde que o hub iniciou"}</div>`;
  }
  if (!d) {
    return `${title}<div class="mid">Ligado</div><div class="sub">${isNum(mod.ms) ? `ping ${num(mod.ms, 0, " ms")}` : "responde na rede"} · ${esc(mod.obs || "sem métricas")}</div>`;
  }
  const m = [];
  const c = d.cpu || {};
  if (isNum(c.percent)) m.push(metric("CPU", num(c.percent, 0), "%", level(c.percent), isNum(c.temp_c) ? `${num(c.temp_c, 0, " °C")}${isNum(c.freq_mhz) ? ` · ${num(c.freq_mhz / 1000, 1, " GHz")}` : ""}` : ""));
  const r = d.ram || {};
  if (isNum(r.percent)) m.push(metric("RAM", num(r.percent, 0), "%", level(r.percent, lim.ram - 10, lim.ram), isNum(r.usada_gb) ? `${num(r.usada_gb, 1)} / ${num(r.total_gb, 0, " GB")}` : ""));
  const g = d.gpu;
  if (g && isNum(g.percent)) m.push(metric("GPU", num(g.percent, 0), "%", level(g.percent), `${isNum(g.temp_c) ? num(g.temp_c, 0, " °C") : ""}${g.nome ? ` · ${g.nome}` : ""}`));
  const k = d.disco || {};
  if (isNum(k.percent)) m.push(metric("Disco", num(k.percent, 0), "%", level(k.percent, lim.disco - 10, lim.disco), isNum(k.usado_gb) ? `${num(k.usado_gb, 0)} / ${num(k.total_gb, 0, " GB")}` : ""));
  const b = d.bateria;
  if (b && isNum(b.percent)) m.push(metric("Bateria", num(b.percent, 0), "%", b.percent <= 15 && !b.carregando ? "crit" : "ok", b.carregando ? "carregando" : "na bateria"));
  const net = d.rede || {};
  const foot = [];
  if (isNum(net.rx_bps) || isNum(net.tx_bps)) foot.push(`↓ ${bps(net.rx_bps)} · ↑ ${bps(net.tx_bps)}`);
  if (isNum(d.uptime_s)) foot.push(`ligado há ${duration(d.uptime_s)}`);
  if (d.host) foot.push(esc(d.host));
  return `${title}<div class="metrics">${m.join("")}</div>${foot.length ? `<div class="sub">${foot.join(" · ")}</div>` : ""}`;
}

function presenca(mod) {
  const d = mod.dados;
  const away = d.estado === "AUSENTE";
  const wait = d.estado === "AGUARDANDO_PORTA";
  const kind = away ? "" : wait ? "warn" : "ok";
  const lines = [];
  if (isNum(d.desde)) lines.push(`desde ${ago(Date.now() / 1000 - d.desde).replace("há ", "")}`.replace("desde agora", "agora mesmo"));
  if (wait && isNum(d.janela_ate)) lines.push(`aguardando pulso da porta (${duration(Math.max(0, d.janela_ate - Date.now() / 1000))})`);
  if (isNum(d.ausente_em) && !away) lines.push(`ausência em ${duration(Math.max(0, d.ausente_em - Date.now() / 1000))}`);
  if (d.wifi) lines.push(`Wi-Fi do celular: ${d.wifi === "connected" ? "conectado" : "desconectado"}`);
  return `${head("presenca", `<span class="badge ${kind || "purple"}">${esc(d.gatilho || "ativo")}</span>`)}<div class="big">${esc(presenceLabel(d.estado))}</div>
    <div class="sub">${lines.map(esc).join("<br>") || "estado real da máquina de presença"}</div>`;
}

function luzes(mod) {
  const ls = (mod.dados && mod.dados.luzes) || [];
  const on = ls.filter((l) => l.estado === "ON").length;
  const off = ls.filter((l) => l.estado === "OFFLINE");
  const chips = ls.map((l) => `<span class="badge ${l.estado === "ON" ? "warn" : l.estado === "OFFLINE" ? "err" : ""}">${esc(l.name)} · ${l.estado === "ON" ? "ligada" : l.estado === "OFF" ? "apagada" : "offline"}</span>`).join("");
  return `${head("luzes", `<button class="btn sm ghost" data-goto="casa">Controlar</button>`)}<div class="big">${on}<small>de ${ls.length} ligada${on === 1 ? "" : "s"}</small></div>
    <div class="chips">${chips}</div>${off.length ? `<div class="err-text">${off.length} sem resposta — veja Controle & Casa</div>` : ""}`;
}

function rede(mod) {
  const d = mod.dados;
  const gw = d.gateway;
  const rows = [
    ["Interface", `${esc(d.lan.iface)}${d.lan.mac ? ` <span class="faint mono">${esc(d.lan.mac)}</span>` : ""}`],
    ["Sub-rede", esc(d.lan.cidr)],
    ["Gateway", gw ? `${esc(gw.ip)}${isNum(gw.ping_ms) ? ` · ${num(gw.ping_ms, 0, " ms")}` : gw.responde === false ? ` · <span class="err-text">sem resposta</span>` : ""}` : "não detectado"],
    ["Tailscale", d.tailscale ? `<span class="mono">${esc(d.tailscale.ip)}</span>` : `<span class="muted">não ativo</span>`],
    ["Host", esc(d.hostname)],
  ];
  const sec = d.alertas_seguranca;
  return `${head("rede", sec ? `<span class="badge err">${sec} alerta${sec > 1 ? "s" : ""}</span>` : "")}<div><div class="sub">IP LAN</div><div class="big mono">${esc(d.lan.ip)}</div></div>
    <dl class="kv">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
}

function impressora(mod, nomes) {
  const d = mod.dados;
  const st = d.imprimindo ? ["imprimindo", "blue"] : d.pausada ? ["pausada", "warn"] : ["ociosa", ""];
  const t = (x) => (x && isNum(x.atual) ? `${num(x.atual, 0)}°${isNum(x.alvo) && x.alvo > 0 ? ` / ${num(x.alvo, 0)}°` : ""}` : "—");
  return `<h2>${esc(nomes.impressora || TITLES.impressora)}<span class="grow"></span><span class="badge ${st[1]}">${st[0]}</span></h2>
    ${isNum(d.progresso) ? `<div class="big">${num(d.progresso, 0)}<small>%</small></div>${bar(d.progresso)}<div class="sub">${esc(d.arquivo || "")}${isNum(d.restante_s) ? ` · faltam ${duration(d.restante_s)}` : ""}</div>` : `<div class="mid">Sem impressão em andamento</div>`}
    <dl class="kv"><dt>Bico</dt><dd>${t(d.bico)}</dd><dt>Mesa</dt><dd>${t(d.mesa)}</dd></dl>`;
}

function perifericos(mod) {
  const items = mod.dados.itens || [];
  const rows = items.map((i) => `<div class="item"><div class="grow"><div class="title">${esc(i.nome)}</div><div class="sub">${esc(i.tipo)} · ${esc(i.fonte)} · ${ago(i.idade_s)}</div></div>
    ${isNum(i.bateria) ? `<div style="width:110px"><div class="mid" style="text-align:right">${i.bateria}<small class="muted">%</small>${i.carregando ? " ⚡" : ""}</div>${bar(i.bateria, i.bateria <= 20 && !i.carregando ? "crit" : "ok")}</div>` : `<span class="badge">sem bateria</span>`}</div>`).join("");
  return `${head("perifericos")}<div class="list">${rows}</div>`;
}

function pihole(mod) {
  const d = mod.dados;
  const on = d.bloqueio === "enabled";
  return `${head("pihole", `<span class="badge ${on ? "ok" : "warn"}">${on ? "bloqueando" : d.bloqueio === "disabled" ? "pausado" : esc(d.bloqueio || "—")}</span>`)}
    <div class="big">${num(d.percent_bloqueado, 1)}<small>% bloqueado</small></div>
    <dl class="kv"><dt>Consultas</dt><dd>${isNum(d.consultas) ? d.consultas.toLocaleString("pt-BR") : "—"}</dd><dt>Bloqueadas</dt><dd>${isNum(d.bloqueadas) ? d.bloqueadas.toLocaleString("pt-BR") : "—"}</dd>
    <dt>Clientes ativos</dt><dd>${num(d.clientes_ativos)}</dd></dl>`;
}

function pi(mod, _n, lim) {
  const d = mod.dados;
  const t = d.temp_c;
  const items = [metric("CPU", num(d.cpu_percent, 0), "%", level(d.cpu_percent)), metric("RAM", num((d.ram || {}).percent, 0), "%", level((d.ram || {}).percent)),
    ...(isNum((d.disco || {}).percent) ? [metric("microSD", num(d.disco.percent, 0), "%", level(d.disco.percent, 80, 92))] : [])];
  return `${head("pi", isNum(t) ? `<span class="badge ${t >= lim.pi_temp ? "err" : ""}">${num(t, 0, " °C")}</span>` : "")}<div class="metrics">${items.join("")}</div>
    <div class="sub">${esc(d.host || "")} · ligada há ${duration(d.uptime_s)}${d.modelo ? ` · ${esc(d.modelo)}` : ""}</div>`;
}

function tablet(mod) {
  const d = mod.dados;
  return `${head("tablet")}<div class="big">${num(d.percent, 0)}<small>% ${d.carregando ? "· carregando ⚡" : "· na bateria"}</small></div>${bar(d.percent, d.percent <= 15 && !d.carregando ? "crit" : "ok")}`;
}

function clima(mod) {
  const d = mod.dados;
  return `${head("clima", d.defasado ? `<span class="badge warn">dado antigo</span>` : "")}<div class="big">${num(d.temp_c, 0)}<small>°C</small></div><div class="sub">${esc(d.cidade)} · ${esc(d.condicao)}</div>
    <div class="sub">mín ${num(d.min_c, 0)}° · máx ${num(d.max_c, 0)}° · chuva ${num(d.chuva_pct, 0, "%")}</div>`;
}

const FN = { presenca, luzes, rede, impressora, perifericos, pihole, pi, tablet, clima };

/** build(id) usado pelo reconciliador. `ctx` = {hud, local}. */
export function buildCard(id, ctx) {
  const mod = (ctx.local && ctx.local[id]) || ctx.hud.modulos[id];
  const lim = ctx.hud.limites || { ram: 90, disco: 90, pi_temp: 75 };
  const nomes = ctx.hud.nomes || {};
  const html = id === "pc" || id === "notebook" || mod.origem === "hub" ? machine(id, mod, lim) : FN[id](mod, nomes, lim);
  const d = mod.dados || {};
  const alert = (mod.origem !== "hub" && id === "pi" && isNum(d.temp_c) && d.temp_c >= lim.pi_temp) || (id === "rede" && d.alertas_seguranca > 0)
    || ((id === "pc" || id === "notebook") && isNum(((d.cpu || {}).temp_c)) && d.cpu.temp_c >= (ctx.hud.limites || {}).cpu_temp);
  return { html, size: SIZE[id], alert };
}
