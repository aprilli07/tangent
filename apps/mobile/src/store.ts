// What stays on this device: an anonymous id, saved cards and cards marked "Know it". There are no
// accounts yet; the id only groups one device's events (e.g. trails completed per person).
import AsyncStorage from '@react-native-async-storage/async-storage';
import { randomUUID } from 'expo-crypto';
import { useSyncExternalStore } from 'react';

import type { Concept } from './api';

export type SavedCard = Pick<Concept, 'id' | 'title' | 'summary' | 'thumbnailUrl'> & { savedAt: string };

type State = { deviceId: string | null; saved: SavedCard[]; known: number[] };

const KEY = 'tangent.v1';
let state: State = { deviceId: null, saved: [], known: [] };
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
    });
  })
  .catch(() => set({ ...state, deviceId: state.deviceId ?? randomUUID() }));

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
