import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  useWindowDimensions,
  View,
  ListViewToken,
} from 'react-native';

import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

import { Concept, generateTrail, track, Trail } from './src/api';
import { TrailCard } from './src/TrailCard';

// Cards stay phone-sized on laptops instead of stretching across the screen.
const MAX_CONTENT_WIDTH = 640;

export default function App() {
  const { width: windowWidth } = useWindowDimensions();
  const width = Math.min(windowWidth, MAX_CONTENT_WIDTH);
  const [seed, setSeed] = useState('Silk Road');
  const [trail, setTrail] = useState<Trail | null>(null);
  const [index, setIndex] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const listRef = useRef<FlatList>(null);

  // FlatList requires a stable callback; changing it between renders throws.
  const onViewable = useRef(({ viewableItems }: { viewableItems: ListViewToken[] }) => {
    const first = viewableItems[0];
    if (!first) return;
    setIndex(first.index ?? 0);
    track('card_view', (first.item as Concept).id);
  }).current;

  const count = trail?.steps.length ?? 0;

  function goTo(next: number) {
    if (!trail || next < 0 || next >= count) return;
    listRef.current?.scrollToIndex({ index: next, animated: true });
    setIndex(next);
  }

  // Desktop users expect arrow keys; swipe still works on touch screens.
  useEffect(() => {
    if (Platform.OS !== 'web') return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement | null)?.tagName === 'INPUT') return;
      if (e.key === 'ArrowRight') goTo(index + 1);
      if (e.key === 'ArrowLeft') goTo(index - 1);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  async function start() {
    setLoading(true);
    setError(null);
    try {
      setTrail(await generateTrail(seed.trim()));
      setIndex(0);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.screen}>
        <StatusBar style="dark" />
        <View style={[styles.column, { width }]}>
          <Text style={styles.logo}>Tangent</Text>
          <View style={styles.row}>
            <TextInput
              style={styles.input}
              value={seed}
              onChangeText={setSeed}
              placeholder="Start from a topic…"
              onSubmitEditing={start}
              returnKeyType="go"
            />
            <Pressable style={styles.go} onPress={start} disabled={loading}>
              <Text style={styles.goText}>Go</Text>
            </Pressable>
          </View>

          {loading && <ActivityIndicator style={{ marginTop: 40 }} />}
          {error && <Text style={styles.error}>{error}</Text>}

          {trail && !loading && (
            <>
              <FlatList
                ref={listRef}
                data={trail.steps}
                keyExtractor={(c) => String(c.id)}
                horizontal
                pagingEnabled
                showsHorizontalScrollIndicator={false}
                onViewableItemsChanged={onViewable}
                onEndReached={() => track('trail_complete')}
                getItemLayout={(_, i) => ({ length: width, offset: width * i, index: i })}
                style={{ flexGrow: 0 }}
                renderItem={({ item, index: i }) => (
                  <View style={{ width, paddingTop: 16 }}>
                    <TrailCard
                      concept={item}
                      from={trail.steps[i - 1]}
                      bridge={i > 0 ? trail.bridges?.[i - 1] : undefined}
                      width={width}
                    />
                  </View>
                )}
              />
              <View style={styles.nav}>
                <Pressable
                  style={[styles.navButton, index === 0 && styles.navDisabled]}
                  onPress={() => goTo(index - 1)}
                  disabled={index === 0}
                >
                  <Text style={styles.navText}>← Back</Text>
                </Pressable>
                <Text style={styles.progress}>
                  {index + 1} / {count}
                </Text>
                <Pressable
                  style={[styles.navButton, index >= count - 1 && styles.navDisabled]}
                  onPress={() => goTo(index + 1)}
                  disabled={index >= count - 1}
                >
                  <Text style={styles.navText}>Next →</Text>
                </Pressable>
              </View>
            </>
          )}
        </View>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f8fafc', paddingTop: 24, alignItems: 'center' },
  column: { flex: 1 },
  logo: {
    fontSize: 22,
    fontWeight: '800',
    marginHorizontal: 16,
    color: '#3730a3',
  },
  row: { flexDirection: 'row', gap: 8, margin: 16 },
  input: {
    flex: 1,
    backgroundColor: '#fff',
    borderRadius: 12,
    paddingHorizontal: 14,
    paddingVertical: 10,
    fontSize: 16,
    borderWidth: 1,
    borderColor: '#e5e7eb',
  },
  go: {
    backgroundColor: '#4f46e5',
    borderRadius: 12,
    paddingHorizontal: 18,
    justifyContent: 'center',
  },
  goText: { color: '#fff', fontWeight: '700' },
  error: { color: '#b91c1c', marginHorizontal: 16 },
  nav: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginHorizontal: 16,
    marginTop: 16,
  },
  navButton: {
    paddingVertical: 8,
    paddingHorizontal: 14,
    borderRadius: 999,
    backgroundColor: '#eef2ff',
  },
  navDisabled: { opacity: 0.4 },
  navText: { color: '#3730a3', fontWeight: '600' },
  progress: { color: '#6b7280' },
});
