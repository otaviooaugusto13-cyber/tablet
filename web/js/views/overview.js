import { state } from "../store.js";
import { visibleIds, hiddenModules } from "../layout.js";
import { reconcile, $ } from "../dom.js";
import { buildCard } from "../cards.js";
import { esc } from "../format.js";

export function render() {
  const hud = state.hud;
  const hudEl = $("#hud"), empty = $("#hud-empty"), banner = $("#alerts"), note = $("#hidden-note");
  if (!hud) {
    hudEl.replaceChildren();
    empty.hidden = false;
    empty.innerHTML = state.error ? `<b>Sem dados da Pi</b>${esc(state.error)}<br><br><button class="btn primary" data-goto="admin">Abrir Admin → Conexão</button>` : `<b>Conectando…</b>aguardando a primeira resposta da Pi`;
    banner.hidden = true; note.hidden = true;
    return;
  }
  const ids = visibleIds(hud, state.local);
  reconcile(hudEl, ids, (id) => buildCard(id, { hud, local: state.local }));
  empty.hidden = ids.length > 0;
  if (!ids.length) empty.innerHTML = "<b>Nenhum módulo online</b>Quando um dispositivo conectar, o card aparece sozinho.";
  const al = hud.alertas || [];
  banner.hidden = !al.length;
  banner.className = `banner ${al.some((a) => a.nivel === "crit") ? "crit" : "warn"}`;
  banner.innerHTML = `<ul>${al.map((a) => `<li>${esc(a.msg)}</li>`).join("")}</ul>`;
  const hid = hiddenModules(hud, state.local);
  note.hidden = !hid.length;
  note.innerHTML = `${hid.length} módulo${hid.length > 1 ? "s" : ""} fora do painel (offline ou sem fonte real): <button class="btn sm ghost" data-goto="admin" data-sub="diag">ver motivos</button>`;
}
