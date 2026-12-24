import { randomUUID } from 'expo-crypto';

import { authHeader, deleteSignIn, signedInId, signOut } from './auth';
import { currentOnboarding, deviceId, forgetEverything, markOnboarded, ready } from './store';

// On a phone, localhost is the phone itself: `make phone` sets this to the laptop's network name.
const API_URL = process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8080';

// What went wrong, worded for the person using the app; `retry` says whether trying again can help.
export class ApiError extends Error {
  constructor(
    message: string,
    readonly retry: boolean,
  ) {
    super(message);
  }
}

function failed(res: Response): ApiError {
  if (res.status === 429) return new ApiError('That was a lot at once. Wait a minute and try again.', true);
  return new ApiError(`Something went wrong on our side (${res.status}). Try again.`, true);
}

async function call(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new ApiError("Can't reach Tangent. Check your connection and try again.", true);
  }
}

// As the person signed in, if there is one. A sign-in that no longer works must not stop the reading.
async function callAsReader(path: string, init: { method?: string; body?: string } = {}): Promise<Response> {
  const type: Record<string, string> = init.body ? { 'Content-Type': 'application/json' } : {};
  const signedIn = await authHeader().catch(() => ({}));
  const res = await call(path, { ...init, headers: { ...type, ...signedIn } });
  return res.status === 401 ? call(path, { ...init, headers: type }) : res;
}

export type Concept = {
  id: number;
  qid: string | null;
  title: string;
  summary: string | null;
  thumbnailUrl: string | null;
  pageviews30d: number;
};

// `otherName` is what matched when it wasn't the title: "WW2" for World War II.
export type SearchResult = Concept & { otherName: string | null };

// Why one step leads to the next. `pending` bridges are being generated: fetchBridge() waits for one.
// `none` means the two summaries don't support a connection, so the card shows no bridge.
export type Bridge = {
  srcId: number;
  dstId: number;
  status: 'ready' | 'none' | 'pending';
  text: string | null;
};

// A video, paper or museum object about a step. `url` is the item's own page: YouTube videos may only
// be watched on YouTube (or its embedded player), so cards link out rather than copy anything.
export type Attachment = {
  contentId: number;
  conceptId: number;
  source: 'youtube' | 'openalex' | 'met' | 'smithsonian';
  kind: 'video' | 'paper' | 'object';
  title: string;
  description: string | null;
  url: string;
  mediaUrl: string | null;
  license: string | null;
  attribution: string | null;
  confidence: number;
};

// bridges[i] explains steps[i] -> steps[i + 1]; media[i] is an item about steps[i], or null.
// `id` reopens the same trail: getTrail(id), and /trail/<id> in the app.
export type Trail = {
  id: string;
  seed: string;
  steps: Concept[];
  score: number;
  bridges: Bridge[];
  media?: (Attachment | null)[];
};

export type EventType =
  | 'card_view'
  | 'know_it'
  | 'go_deeper'
  | 'branch'
  | 'save'
  | 'skip'
  | 'share'
  | 'trail_complete'
  | 'feed_view'
  | 'feed_open'
  | 'onboarding_start'
  | 'onboarding_complete'
  | 'onboarding_skip';

// Signed in, the trail steers past what they already know.
export async function generateTrail(seedTitle: string, length = 6): Promise<Trail> {
  const res = await callAsReader('/api/trails/generate', { method: 'POST', body: JSON.stringify({ seedTitle, length }) });
  if (res.status === 404) {
    throw new ApiError(`No topic called "${seedTitle}". Pick one of the suggestions as you type.`, false);
  }
  if (res.status === 422) {
    throw new ApiError(`"${seedTitle}" doesn't lead anywhere yet. Try a broader topic.`, false);
  }
  if (!res.ok) throw failed(res);
  return res.json();
}

// A trail on the start screen, ready to open by id. `stops` are the titles after the first.
export type FeedCard = { trailId: string; title: string; reason: string; stops: string[]; thumbnailUrl: string | null };
// `id` names the list in feed_view and feed_open events.
export type Feed = { id: string | null; personal: boolean; trails: FeedCard[] };

// Today's trails, or this person's when signed in. Null on any failure: the start screen works without.
export async function getFeed(): Promise<Feed | null> {
  try {
    const res = await callAsReader('/api/feed');
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

// Topic titles for the start box. Empty on any failure: suggestions are a convenience.
export async function searchTopics(q: string, signal?: AbortSignal): Promise<SearchResult[]> {
  try {
    const res = await fetch(`${API_URL}/api/concepts/search?limit=6&q=${encodeURIComponent(q)}`, { signal });
    return res.ok ? await res.json() : [];
  } catch {
    return [];
  }
}

export async function getTrail(id: string): Promise<Trail> {
  const res = await call(`/api/trails/${encodeURIComponent(id)}`);
  if (res.status === 404 || res.status === 400) throw new ApiError('This trail does not exist.', false);
  if (!res.ok) throw failed(res);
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

export type Interest = { slug: string; name: string; emoji: string };

export async function getInterests(): Promise<Interest[]> {
  const res = await call('/api/onboarding/interests');
  if (!res.ok) throw failed(res);
  return res.json();
}

// About 15 topics from these interests, to sort into "know it" and "new to me".
export async function getOnboardingCards(interests: string[]): Promise<Concept[]> {
  const res = await call(`/api/onboarding/cards?interests=${interests.map(encodeURIComponent).join(',')}`);
  if (!res.ok) throw failed(res);
  return res.json();
}

// Tells the API who signed in, which creates their user row, and gives them the welcome answers from
// this device if nobody has them yet. If it fails, the next start or sign-in tries again.
export async function syncAccount(): Promise<void> {
  try {
    await ready;
    const headers = await authHeader();
    const res = await fetch(`${API_URL}/api/me`, { headers });
    if (!res.ok) return;
    const me: { onboarded: boolean } = await res.json();
    const account = signedInId();
    if (!account) return;
    const answers = currentOnboarding();
    if (answers && !answers.account) {
      const { interests, known, unknown } = answers;
      const saved = await fetch(`${API_URL}/api/me/onboarding`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...headers },
        body: JSON.stringify({ interests, known, unknown }),
      });
      if (saved.ok) markOnboarded(account, answers);
    } else if (me.onboarded) {
      markOnboarded(account);
    }
  } catch {
    // offline: nothing to show, nothing lost
  }
}

// Deletes the account everywhere: all that Tangent knows, the sign-in, and what is on this device. The
// sign-in goes after the data, because without it a failed deletion couldn't be tried again.
export async function deleteAccount(): Promise<void> {
  const failed = new ApiError("Your account wasn't fully deleted. Check your connection and try again.", true);
  const headers = await authHeader();
  if (!headers.Authorization) throw failed;
  const res = await call('/api/me', { method: 'DELETE', headers });
  if (!res.ok || !(await deleteSignIn().catch(() => false))) throw failed;
  await forgetEverything();
  await signOut();
}

// Fire-and-forget: a lost analytics event must never break the reading experience. userId is the
// anonymous device id (store.ts); for someone signed in, the API files the event under their account.
export async function track(type: EventType, conceptId?: number, trailId?: string, props: Record<string, unknown> = {}) {
  const body = JSON.stringify({
    events: [
      {
        eventId: randomUUID(),
        type,
        userId: deviceId() ?? undefined,
        trailId,
        conceptId,
        occurredAt: new Date().toISOString(),
        props,
      },
    ],
  });
  try {
    const headers = { 'Content-Type': 'application/json', ...(await authHeader()) };
    await fetch(`${API_URL}/api/events`, { method: 'POST', headers, body });
  } catch {
    // dropped
  }
}
