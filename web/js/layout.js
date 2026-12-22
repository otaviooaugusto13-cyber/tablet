// Regras do HUD dinâmico (puras): quais cards aparecem e em que ordem. O CSS (flex-grow) faz o reagrupamento visual.
export const ORDER = ["presenca", "luzes", "pc", "notebook", "rede", "impressora", "perifericos", "pihole", "pi", "tablet", "clima"];
export const TITLES = {
  presenca: "Presença", luzes: "Luzes", pc: "PC principal", notebook: "Notebook", rede: "Rede", impressora: "Impressora 3D",
  perifericos: "Periféricos", pihole: "Pi-hole", pi: "Raspberry Pi", tablet: "Este tablet", clima: "Clima",
};
export const SIZE = { pc: "wide", notebook: "wide", perifericos: "wide", clima: "small", presenca: "small" };

/** IDs que devem estar no grid: módulos `visivel` do backend (online e não escondidos) + cards locais reais (ex.: bateria do tablet). */
export function visibleIds(hud, local = {}) {
  const mods = (hud && hud.modulos) || {};
  const ids = ORDER.filter((id) => (mods[id] && mods[id].visivel) || (local[id] && local[id].visivel));
  return ids;
}

/** Módulos que NÃO aparecem no HUD, com o motivo REAL (vai para Admin → Diagnóstico). */
export function hiddenModules(hud, local = {}) {
  const mods = (hud && hud.modulos) || {};
  return ORDER.filter((id) => mods[id] && !mods[id].visivel && !(local[id] && local[id].visivel)).map((id) => ({
    id, titulo: TITLES[id], estado: mods[id].estado, escondido: !!mods[id].escondido,
    motivo: mods[id].escondido ? "desativado em Admin → Exibição" : mods[id].motivo || "sem dados",
  }));
}

/** Diferença entre dois conjuntos de ids: o que entra, sai e fica. */
export function diffIds(prev, next) {
  const p = new Set(prev), n = new Set(next);
  return { enter: next.filter((x) => !p.has(x)), leave: prev.filter((x) => !n.has(x)), stay: next.filter((x) => p.has(x)) };
}
