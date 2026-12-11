import { Link, useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { ApiError, getTrail, Trail } from '../../api';
import { MAX_CONTENT_WIDTH, shared } from '../../layout';
import { TrailPager } from '../../TrailPager';

// /trail/<id>: a saved trail. The same URL opens it on the web, and tangent://trail/<id> on a phone.
export default function TrailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const width = Math.min(useWindowDimensions().width, MAX_CONTENT_WIDTH);
  const [loaded, setLoaded] = useState<{ id: string; attempt: number; trail?: Trail; error?: ApiError } | null>(
    null,
  );
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    getTrail(id).then(
      (trail) => live && setLoaded({ id, attempt, trail }),
      (e: unknown) =>
        live && setLoaded({ id, attempt, error: e instanceof ApiError ? e : new ApiError(String(e), true) }),
    );
    return () => {
      live = false;
    };
  }, [id, attempt]);

  const current = loaded?.id === id && loaded.attempt === attempt ? loaded : null;
  return (
    <SafeAreaView style={shared.screen}>
      <View style={[shared.column, { width }]}>
        <View style={styles.header}>
          <Link href="/" asChild>
            <Pressable accessibilityRole="link">
              <Text style={shared.logo}>Tangent</Text>
            </Pressable>
          </Link>
          {current?.trail && <Text style={styles.seed}>from {current.trail.seed}</Text>}
        </View>
        {!current && <ActivityIndicator style={{ marginTop: 40 }} />}
        {current?.error && (
          <View>
            <Text style={shared.error}>{current.error.message}</Text>
            {current.error.retry && (
              <Pressable
                style={StyleSheet.flatten([shared.pill, styles.home])}
                onPress={() => setAttempt((a) => a + 1)}
              >
                <Text style={shared.pillText}>Try again</Text>
              </Pressable>
            )}
            <Link href="/" asChild>
              <Pressable style={StyleSheet.flatten([shared.pill, styles.home])}>
                <Text style={shared.pillText}>Start a new trail</Text>
              </Pressable>
            </Link>
          </View>
        )}
        {current?.trail && <TrailPager key={current.trail.id} trail={current.trail} width={width} />}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', marginRight: 16 },
  seed: { color: '#6b7280', fontSize: 13 },
  home: { alignSelf: 'flex-start', marginHorizontal: 16, marginTop: 16 },
});
