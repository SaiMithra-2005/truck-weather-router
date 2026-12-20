const BASE = import.meta.env.VITE_API_URL || '';

export async function analyzeTrip(payload) {
  let res;
  try {
    res = await fetch(`${BASE}/api/analyze/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new Error('Could not reach the server. Check your connection and try again.');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status}).`);
  return data;
}
