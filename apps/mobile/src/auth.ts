// Signing in with Google, through Supabase. It's optional: everything works signed out, and an account
// only ties what you read to you instead of to this device.
import AsyncStorage from '@react-native-async-storage/async-storage';
import { createClient, type Session } from '@supabase/supabase-js';
import Constants from 'expo-constants';
import { digest, getRandomValues, randomUUID } from 'expo-crypto';
import * as Linking from 'expo-linking';
import * as WebBrowser from 'expo-web-browser';
import { useSyncExternalStore } from 'react';
import { AppState, Platform } from 'react-native';

// Phones have no Web Crypto. Without it Supabase makes its one-time sign-in secret with Math.random.
if (Platform.OS !== 'web' && !globalThis.crypto?.subtle) {
  Object.defineProperty(globalThis, 'crypto', {
    configurable: true,
    value: { getRandomValues, randomUUID, subtle: { digest } },
  });
}

const { supabaseUrl, supabaseKey } = (Constants.expoConfig?.extra ?? {}) as Record<string, string | null>;

const supabase =
  supabaseUrl && supabaseKey
    ? createClient(supabaseUrl, supabaseKey, {
        auth: {
          flowType: 'pkce',
          detectSessionInUrl: Platform.OS === 'web', // finishes sign-in when Google sends the browser back
          ...(Platform.OS === 'web' ? {} : { storage: AsyncStorage }),
        },
      })
    : null;

export type Account = { id: string; name: string; email: string | null };

// `loading` until the stored session has been read, so the app doesn't flash "Sign in" at someone who is.
type State = { status: 'loading' | 'in' | 'out' | 'unavailable'; account: Account | null; error: string | null };

let state: State = { status: supabase ? 'loading' : 'unavailable', account: null, error: null };
const listeners = new Set<() => void>();

function set(next: Partial<State>) {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
}

function show(session: Session | null) {
  if (!session) return set({ status: 'out', account: null });
  const { id, email, user_metadata: about } = session.user;
  if (state.account?.id === id) return; // the same person: a refreshed token or a refocused tab
  set({ status: 'in', account: { id, name: about?.full_name || email || 'You', email: email ?? null }, error: null });
}

const FAILED = "Sign-in didn't finish. Try again.";

if (supabase) {
  supabase.auth.onAuthStateChange((_event, session) => show(session));
  supabase.auth.initialize().then(({ error }) => {
    if (error) set({ error: FAILED });
  });
  if (Platform.OS !== 'web') {
    AppState.addEventListener('change', (s) => {
      if (s === 'active') supabase.auth.startAutoRefresh();
      else supabase.auth.stopAutoRefresh();
    });
  }
}

export function useAuth(): State {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => state,
    () => state,
  );
}

// On the web this leaves the page, and Google returns to it. On a phone a browser sheet opens on top.
export async function signIn(): Promise<void> {
  if (!supabase) return;
  set({ error: null });
  const web = Platform.OS === 'web';
  const redirectTo = web ? `${window.location.origin}/account` : Linking.createURL('/account');
  try {
    const { data, error } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: { redirectTo, skipBrowserRedirect: !web, queryParams: { prompt: 'select_account' } },
    });
    if (error) throw error;
    if (web) return;
    const result = await WebBrowser.openAuthSessionAsync(data.url!, redirectTo);
    if (result.type !== 'success') return; // closed the sheet
    const code = new URL(result.url).searchParams.get('code');
    if (!code) throw new Error('no code');
    const exchanged = await supabase.auth.exchangeCodeForSession(code);
    if (exchanged.error) throw exchanged.error;
  } catch {
    set({ error: FAILED });
  }
}

// Only this device; saved cards stay on it.
export async function signOut(): Promise<void> {
  await supabase?.auth.signOut({ scope: 'local' });
}

// Removes the sign-in at Supabase (infra/supabase/delete_account.sql). See deleteAccount in api.ts.
export async function deleteSignIn(): Promise<boolean> {
  if (!supabase) return false;
  const { error } = await supabase.rpc('delete_account');
  return !error;
}

export function signedInId(): string | null {
  return state.account?.id ?? null;
}

// The header that tells the API who is asking; empty when signed out. Renews an expired token first.
export async function authHeader(): Promise<Record<string, string>> {
  const token = (await supabase?.auth.getSession())?.data.session?.access_token;
  return token ? { Authorization: `Bearer ${token}` } : {};
}
