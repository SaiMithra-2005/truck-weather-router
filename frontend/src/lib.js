export const LEVELS = ['Low', 'Moderate', 'High', 'Severe', 'No Travel'];
export const LEVEL_COLORS = ['#2f9e63', '#e0b400', '#f08a00', '#d6372c', '#5b0e1d'];
export const ROUTE_COLORS = ['#1d4ed8', '#7c3aed', '#0e7490'];

export const fmtTime = (iso) =>
  new Date(iso).toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

export const fmtDuration = (hours) => {
  const m = Math.round(hours * 60);
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`;
};

export const addHours = (iso, h) => new Date(new Date(iso).getTime() + h * 3600e3).toISOString();

// <input type="datetime-local"> wants local time without a zone.
export const toLocalInput = (d) => {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};

const hex = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));

/** Smooth colour for a fractional risk level (0..4) so the heat band blends between levels. */
export function levelColor(v) {
  const x = Math.max(0, Math.min(4, v));
  const i = Math.min(3, Math.floor(x));
  const t = x - i;
  const a = hex(LEVEL_COLORS[i]);
  const b = hex(LEVEL_COLORS[i + 1]);
  return `rgb(${a.map((c, k) => Math.round(c + (b[k] - c) * t)).join(',')})`;
}
