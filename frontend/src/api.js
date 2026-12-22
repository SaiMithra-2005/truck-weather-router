const BASE = import.meta.env.VITE_API_URL || '';
const LATLON = /^\s*-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?\s*$/;

/**
 * Look the place up from the browser (the visitor's own connection is rarely blocked,
 * unlike a shared cloud server). If that fails, send the text and let the server try
 * its own backup lookups.
 */
async function resolvePlace(text) {
  const q = text.trim();
  if (LATLON.test(q)) return q; // the server reads "lat,lon" directly
  try {
    const url = `https://nominatim.openstreetmap.org/search?${new URLSearchParams({ q, format: 'jsonv2', limit: '1' })}`;
    const res = await fetch(url);
    const data = await res.json();
    if (data.length) return { label: q, lat: Number(data[0].lat), lon: Number(data[0].lon) };
  } catch {
    /* fall through to the server */
  }
  return q;
}

export async function analyzeTrip(payload) {
  const [origin, destination] = await Promise.all([resolvePlace(payload.origin), resolvePlace(payload.destination)]);
  let res;
  try {
    res = await fetch(`${BASE}/api/analyze/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...payload, origin, destination }),
    });
  } catch {
    throw new Error('Could not reach the server. Check your connection and try again.');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status}).`);
  return data;
}
