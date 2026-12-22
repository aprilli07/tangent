// What stays on this device: an anonymous id, saved cards and cards marked "Know it". The id
// groups the events of someone who isn't signed in (auth.ts).
import AsyncStorage from '@react-native-async-storage/async-storage';
import { randomUUID } from 'expo-crypto';
import { useSyncExternalStore } from 'react';

import type { Concept } from './api';

export type SavedCard = Pick<Concept, 'id' | 'title' | 'summary' | 'thumbnailUrl'> & { savedAt: string };

// Answers from the welcome screens. `account` is who they were saved for; null until someone signs in.
export type Onboarding = { interests: string[]; known: number[]; unknown: number[]; account: string | null };

type State = {
  deviceId: string | null;
  saved: SavedCard[];
  known: number[];
  onboarding: Onboarding | null;
  welcomeDismissed: boolean;
  onboardedAccounts: string[]; // accounts the API says have done it, here or on another device
};

const KEY = 'tangent.v1';
let state: State = {
  deviceId: null,
  saved: [],
  known: [],
  onboarding: null,
  welcomeDismissed: false,
  onboardedAccounts: [],
};
const listeners = new Set<() => void>();

function set(next: State) {
  state = next;
  listeners.forEach((l) => l());
  AsyncStorage.setItem(KEY, JSON.stringify(state)).catch(() => {});
}

// Loaded once at startup; until then the lists are empty and the device id is null.
export const ready: Promise<void> = AsyncStorage.getItem(KEY)
  .then((raw) => {
    const stored = raw ? (JSON.parse(raw) as Partial<State>) : {};
    set({
      deviceId: stored.deviceId ?? randomUUID(),
      saved: stored.saved ?? [],
      known: stored.known ?? [],
      onboarding: stored.onboarding ?? null,
      welcomeDismissed: stored.welcomeDismissed ?? false,
      onboardedAccounts: stored.onboardedAccounts ?? [],
    });
  })
  .catch(() => set({ ...state, deviceId: state.deviceId ?? randomUUID() }));

// A new device id too, so what comes next can't be tied to what was deleted.
export async function forgetEverything(): Promise<void> {
  set({ deviceId: randomUUID(), saved: [], known: [], onboarding: null, welcomeDismissed: false, onboardedAccounts: [] });
}

export function deviceId(): string | null {
  return state.deviceId;
}

export function useStore(): State {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => state,
  );
}

export function toggleSaved(c: Pick<Concept, 'id' | 'title' | 'summary' | 'thumbnailUrl'>): boolean {
  const isSaved = state.saved.some((s) => s.id === c.id);
  const saved = isSaved
    ? state.saved.filter((s) => s.id !== c.id)
    : [
        { id: c.id, title: c.title, summary: c.summary, thumbnailUrl: c.thumbnailUrl, savedAt: new Date().toISOString() },
        ...state.saved,
      ];
  set({ ...state, saved });
  return !isSaved;
}

export function markKnown(id: number) {
  if (!state.known.includes(id)) set({ ...state, known: [...state.known, id] });
}

export function finishOnboarding(answers: Omit<Onboarding, 'account'>) {
  const known = [...new Set([...state.known, ...answers.known])].filter((id) => !answers.unknown.includes(id));
  set({ ...state, known, onboarding: { ...answers, account: null } });
}

export function dismissWelcome() {
  set({ ...state, welcomeDismissed: true });
}

export function currentOnboarding(): Onboarding | null {
  return state.onboarding;
}

// This account has done onboarding; `answers` are the ones just saved to it, if any.
export function markOnboarded(account: string, answers?: Onboarding) {
  set({
    ...state,
    // answers given again while the old ones were being sent still need sending
    onboarding: answers && state.onboarding === answers ? { ...answers, account } : state.onboarding,
    onboardedAccounts: [...new Set([...state.onboardedAccounts, account])],
  });
}

// Whether to offer the welcome screens to this person (null: signed out).
export function needsWelcome(s: State, account: string | null): boolean {
  if (s.deviceId === null || s.welcomeDismissed) return false; // not loaded yet, or said no
  if (account && s.onboardedAccounts.includes(account)) return false;
  // Answers on this device count unless they belong to someone else's account.
  return !s.onboarding || (account !== null && s.onboarding.account !== null && s.onboarding.account !== account);
}
