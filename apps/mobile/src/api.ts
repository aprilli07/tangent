// On a phone, localhost is the phone itself: set EXPO_PUBLIC_API_URL to your laptop's LAN IP,
// e.g. EXPO_PUBLIC_API_URL=http://192.168.1.20:8080 npx expo start
const API_URL = process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8080';

export type Concept = {
  id: number;
  qid: string | null;
  title: string;
  summary: string | null;
  thumbnailUrl: string | null;
  pageviews30d: number;
};

// Why one step leads to the next. `pending` bridges are being generated: fetchBridge() waits for one.
// `none` means the two summaries don't support a connection, so the card shows no bridge.
export type Bridge = {
  srcId: number;
  dstId: number;
  status: 'ready' | 'none' | 'pending';
  text: string | null;
};

// bridges[i] explains steps[i] -> steps[i + 1].
// `id` reopens the same trail: getTrail(id), and /trail/<id> in the app.
export type Trail = { id: string; seed: string; steps: Concept[]; score: number; bridges: Bridge[] };

export type EventType =
  'card_view' | 'know_it' | 'go_deeper' | 'branch' | 'save' | 'skip' | 'share' | 'trail_complete';

export async function generateTrail(seedTitle: string, length = 6): Promise<Trail> {
  const res = await fetch(`${API_URL}/api/trails/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ seedTitle, length }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ?? `Trail request failed (${res.status})`);
  }
  return res.json();
}

export async function getTrail(id: string): Promise<Trail> {
  const res = await fetch(`${API_URL}/api/trails/${encodeURIComponent(id)}`);
  if (res.status === 404 || res.status === 400) throw new Error('This trail does not exist.');
  if (!res.ok) throw new Error(`Trail request failed (${res.status})`);
  return res.json();
}

// Waits while the bridge is generated (about a second). Null when it can't be had right now.
export async function fetchBridge(srcId: number, dstId: number): Promise<Bridge | null> {
  try {
    const res = await fetch(`${API_URL}/api/bridges?src=${srcId}&dst=${dstId}`);
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

// Idempotency key for the events sink. Not cryptographic; swap for expo-crypto's randomUUID later.
function uuid(): string {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

// Fire-and-forget: a lost analytics event must never break the reading experience.
export function track(type: EventType, conceptId?: number, props: Record<string, unknown> = {}) {
  fetch(`${API_URL}/api/events`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      events: [{ eventId: uuid(), type, conceptId, occurredAt: new Date().toISOString(), props }],
    }),
  }).catch(() => {});
}
