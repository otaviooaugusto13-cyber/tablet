// Utilitários de DOM: toast, modal de confirmação, botão ocupado e o reconciliador do HUD (entra/sai/reagrupa com FLIP leve).
import { esc } from "./format.js";
import { diffIds } from "./layout.js";

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function toast(msg, kind = "") {
  const box = $("#toasts");
  const t = document.createElement("div");
  t.className = `toast ${kind}`;
  t.textContent = msg;
  box.appendChild(t);
  setTimeout(() => { t.style.opacity = "0"; setTimeout(() => t.remove(), 250); }, kind === "err" ? 7000 : 3500);
}

export function confirmModal({ title, text, okLabel = "Confirmar", danger = false }) {
  return new Promise((resolve) => {
    const m = document.createElement("div");
    m.className = "modal";
    m.setAttribute("role", "dialog");
    m.innerHTML = `<div class="box"><h3>${esc(title)}</h3><div class="sub">${esc(text)}</div>
      <div class="actions"><button class="btn ghost grow" data-r="0">Cancelar</button><button class="btn ${danger ? "danger" : "primary"} grow" data-r="1">${esc(okLabel)}</button></div></div>`;
    m.addEventListener("click", (e) => {
      const r = e.target.closest("[data-r]");
      if (r || e.target === m) { m.remove(); resolve(!!(r && r.dataset.r === "1")); }
    });
    document.body.appendChild(m);
  });
}

/** Marca o botão como ocupado (spinner) enquanto a promessa roda. Devolve o resultado da promessa. */
export async function busy(btn, promise) {
  if (btn) { btn.classList.add("busy"); btn.disabled = true; }
  try { return await promise; } finally { if (btn) { btn.classList.remove("busy"); btn.disabled = false; } }
}

/**
 * Mantém `container` com exatamente os cards `ids` (na ordem). Só reescreve o HTML de um card se mudou.
 * Cards novos entram com animação; os que saem somem e são removidos; os demais deslizam para a nova posição (FLIP).
 */
export function reconcile(container, ids, build) {
  const reduce = globalThis.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const els = new Map($$(":scope > .card[data-id]", container).filter((e) => !e.classList.contains("leaving")).map((e) => [e.dataset.id, e]));
  const { enter, leave, stay } = diffIds([...els.keys()], ids);
  const before = new Map(stay.map((id) => [id, els.get(id).getBoundingClientRect()]));

  for (const id of leave) {
    const el = els.get(id);
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 260);
  }
  ids.forEach((id, i) => {
    let el = els.get(id);
    const b = build(id);
    if (!el) {
      el = document.createElement("section");
      el.className = "card";
      el.dataset.id = id;
    }
    if (el._html !== b.html) { el.innerHTML = b.html; el._html = b.html; }
    el.dataset.size = b.size || "";
    el.classList.toggle("alert", !!b.alert);
    const at = [...container.children].filter((e) => !e.classList.contains("leaving"))[i];
    if (at !== el) container.insertBefore(el, at || null);
  });
  if (reduce || !el_anim_supported()) return { enter, leave };
  for (const id of stay) {
    const el = container.querySelector(`:scope > .card[data-id="${id}"]`);
    const a = before.get(id), z = el.getBoundingClientRect();
    const dx = a.left - z.left, dy = a.top - z.top;
    if ((Math.abs(dx) > 2 || Math.abs(dy) > 2) && el.animate) {
      el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], { duration: 240, easing: "cubic-bezier(.2,.7,.2,1)" });
    }
  }
  return { enter, leave };
}
const el_anim_supported = () => typeof Element !== "undefined" && !!Element.prototype.animate;
