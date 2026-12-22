// Aparência por aparelho (localStorage): tema, escala, densidade, efeitos. Troca instantânea, sem recarregar.
const KEY = "cc.ui";
export const SCALES = { small: 0.9, normal: 1, large: 1.15, xlarge: 1.3 };
export const DEFAULTS = { theme: null, scale: "normal", density: "comfortable", fx: "glass" };

export function load(storage = globalThis.localStorage) {
  try { return { ...DEFAULTS, ...JSON.parse(storage.getItem(KEY) || "{}") }; } catch { return { ...DEFAULTS }; }
}
export function save(prefs, storage = globalThis.localStorage) { try { storage.setItem(KEY, JSON.stringify(prefs)); } catch { /* sem storage */ } }

/** Tema efetivo: escolha do usuário > padrão do servidor > escuro. */
export function effectiveTheme(prefs, serverDefault) {
  return prefs.theme === "light" || prefs.theme === "dark" ? prefs.theme : serverDefault === "light" ? "light" : "dark";
}
export function apply(prefs, serverDefault, root = globalThis.document && document.documentElement) {
  if (!root) return;
  root.dataset.theme = effectiveTheme(prefs, serverDefault);
  root.dataset.density = prefs.density === "compact" ? "compact" : "comfortable";
  root.dataset.fx = prefs.fx === "lite" ? "lite" : "glass";
  root.style.setProperty("--scale", String(SCALES[prefs.scale] || 1));
  const meta = globalThis.document && document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = root.dataset.theme === "light" ? "#f3f4f7" : "#08090c";
}
