export function compact(n) {
  if (n == null || Number.isNaN(n)) return "–";
  const a = Math.abs(n);
  if (a >= 1e12) return (n / 1e12).toFixed(a >= 1e13 ? 1 : 2) + "万亿";
  if (a >= 1e8) return (n / 1e8).toFixed(a >= 1e10 ? 0 : a >= 1e9 ? 1 : 2).replace(/\.0+$/, "") + "亿";
  if (a >= 1e4) return (n / 1e4).toFixed(a >= 1e7 ? 0 : a >= 1e6 ? 1 : 2).replace(/\.0+$/, "") + "万";
  if (a >= 1e3) return (n / 1e3).toFixed(a >= 1e5 ? 0 : 1).replace(/\.0$/, "") + "千";
  return String(Math.round(n));
}

export const money = (n) => (n == null ? "–" : "¥" + compact(n));
export const dollars = (n) => (n == null ? "–" : "¥" + Math.round(n).toLocaleString("zh-CN"));
export const int = (n) => (n == null ? "–" : Math.round(n).toLocaleString("zh-CN"));
export const pct = (x, d = 1) => (x == null ? "–" : (x * 100).toFixed(d) + "%");

export function yieldValue(y, v) {
  return y.unit === "usd" ? money(v) : compact(v);
}

export function popShort(n) {
  if (n == null || Number.isNaN(n)) return "–";
  if (n >= 1e8) return (n / 1e8).toFixed(2).replace(/\.?0+$/, "") + "亿";
  if (n >= 1e4) return (n / 1e4).toFixed(n >= 1e6 ? 0 : 1).replace(/\.0$/, "") + "万";
  return int(n);
}

export const esc = (s) =>
  String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
