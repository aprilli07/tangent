import { Link } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { deleteAccount } from '../api';
import { signIn, signOut, useAuth } from '../auth';
import { MAX_CONTENT_WIDTH, shared } from '../layout';

// Google sends the browser back here after sign-in.
export default function AccountScreen() {
  const width = Math.min(useWindowDimensions().width, MAX_CONTENT_WIDTH);
  const { status, account, error } = useAuth();
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState<'no' | 'sure?' | 'done'>('no');
  const [problem, setProblem] = useState<string | null>(null);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    await action();
    setBusy(false);
  }

  async function removeAccount() {
    setProblem(null);
    try {
      await deleteAccount();
      setDeleting('done');
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <SafeAreaView style={shared.screen}>
      <View style={[shared.column, { width }]}>
        <View style={styles.header}>
          <Link href="/" asChild>
            <Pressable accessibilityRole="link">
              <Text style={shared.logo}>Tangent</Text>
            </Pressable>
          </Link>
          <Text style={styles.heading}>Account</Text>
        </View>
        <View style={styles.body}>
          {status === 'loading' && <ActivityIndicator />}
          {status === 'unavailable' && <Text style={styles.muted}>Sign-in isn&apos;t set up on this copy of Tangent.</Text>}
          {status === 'in' && account && (
            <>
              <Text style={styles.title}>{account.name}</Text>
              {account.email && account.email !== account.name ? <Text style={styles.muted}>{account.email}</Text> : null}
              <Link href="/" asChild>
                <Pressable accessibilityRole="button" style={StyleSheet.flatten([styles.primary, styles.spaced])}>
                  <Text style={styles.primaryText}>Start a trail</Text>
                </Pressable>
              </Link>
              <Link href="/welcome" asChild>
                <Pressable accessibilityRole="button" style={shared.pill}>
                  <Text style={shared.pillText}>Change my interests</Text>
                </Pressable>
              </Link>
              <Pressable accessibilityRole="button" style={shared.pill} disabled={busy} onPress={() => run(signOut)}>
                <Text style={shared.pillText}>Sign out</Text>
              </Pressable>
              {deleting === 'sure?' ? (
                <View style={styles.danger}>
                  <Text style={styles.dangerTitle}>Delete your account?</Text>
                  <Text style={styles.dangerText}>
                    This removes your sign-in, your interests, what you&apos;ve read and what Tangent thinks you know, and the
                    saved cards on this device. It can&apos;t be undone.
                  </Text>
                  <View style={styles.choices}>
                    <Pressable accessibilityRole="button" style={styles.delete} disabled={busy} onPress={() => run(removeAccount)}>
                      <Text style={styles.primaryText}>{busy ? 'Deleting…' : 'Delete everything'}</Text>
                    </Pressable>
                    <Pressable accessibilityRole="button" style={shared.pill} disabled={busy} onPress={() => setDeleting('no')}>
                      <Text style={shared.pillText}>Keep it</Text>
                    </Pressable>
                  </View>
                  {problem && <Text style={styles.dangerText}>{problem}</Text>}
                </View>
              ) : (
                <Pressable accessibilityRole="button" style={styles.spaced} disabled={busy} onPress={() => setDeleting('sure?')}>
                  <Text style={styles.quiet}>Delete my account</Text>
                </Pressable>
              )}
            </>
          )}
          {status === 'out' && (
            <>
              {deleting === 'done' && <Text style={styles.muted}>Your account and its data are deleted.</Text>}
              <Text style={styles.title}>Sign in to Tangent</Text>
              <Text style={styles.muted}>
                With an account, trails fit what you already know, on any device. You can keep reading without one.
              </Text>
              <Pressable
                accessibilityRole="button"
                style={StyleSheet.flatten([styles.primary, styles.spaced])}
                disabled={busy}
                onPress={() => run(signIn)}
              >
                <Text style={styles.primaryText}>{busy ? 'Opening Google…' : 'Continue with Google'}</Text>
              </Pressable>
            </>
          )}
          {error && status !== 'in' && <Text style={shared.error}>{error}</Text>}
          <Link href="/privacy" style={styles.quiet}>
            What Tangent stores about you
          </Link>
        </View>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', marginRight: 16 },
  heading: { fontSize: 17, fontWeight: '700', color: '#111827' },
  body: { alignItems: 'center', gap: 10, marginTop: 64, marginHorizontal: 24 },
  title: { fontSize: 20, fontWeight: '700', color: '#111827' },
  muted: { color: '#6b7280', fontSize: 15, textAlign: 'center' },
  primary: { backgroundColor: '#4f46e5', borderRadius: 12, paddingHorizontal: 20, paddingVertical: 12 },
  primaryText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  spaced: { marginTop: 12 },
  quiet: { color: '#6b7280', fontSize: 14, textDecorationLine: 'underline', marginTop: 8 },
  danger: { backgroundColor: '#fef2f2', borderRadius: 12, padding: 16, gap: 10, marginTop: 12 },
  dangerTitle: { color: '#991b1b', fontSize: 16, fontWeight: '700' },
  dangerText: { color: '#7f1d1d', fontSize: 14, lineHeight: 20 },
  choices: { flexDirection: 'row', gap: 8, alignItems: 'center' },
  delete: { backgroundColor: '#b91c1c', borderRadius: 999, paddingHorizontal: 16, paddingVertical: 8 },
});
