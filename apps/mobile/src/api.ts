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

export type Trail = { steps: Concept[]; score: number };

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
