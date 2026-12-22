import { Link } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { signIn, signOut, useAuth } from '../auth';
import { MAX_CONTENT_WIDTH, shared } from '../layout';

// Google sends the browser back here after sign-in.
export default function AccountScreen() {
  const width = Math.min(useWindowDimensions().width, MAX_CONTENT_WIDTH);
  const { status, account, error } = useAuth();
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    await action();
    setBusy(false);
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
            </>
          )}
          {status === 'out' && (
            <>
              <Text style={styles.title}>Sign in to Tangent</Text>
              <Text style={styles.muted}>
                Soon, trails will fit what you already know, and an account is how Tangent will remember. You can keep
                reading without one.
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
});
