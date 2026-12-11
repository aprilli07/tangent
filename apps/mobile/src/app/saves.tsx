import { Link, router } from 'expo-router';
import { useState } from 'react';
import { FlatList, Image, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { ApiError, generateTrail } from '../api';
import { MAX_CONTENT_WIDTH, shared } from '../layout';
import { SavedCard, toggleSaved, useStore } from '../store';
import { openWikipedia } from '../TrailCard';

// Cards saved on this device, newest first. Each can be read on Wikipedia or start its own trail.
export default function Saves() {
  const width = Math.min(useWindowDimensions().width, MAX_CONTENT_WIDTH);
  const { saved } = useStore();
  const [starting, setStarting] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function startFrom(card: SavedCard) {
    setStarting(card.id);
    setError(null);
    try {
      const trail = await generateTrail(card.title);
      router.push({ pathname: '/trail/[id]', params: { id: trail.id } });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setStarting(null);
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
          <Text style={styles.heading}>Saved</Text>
        </View>
        {error && <Text style={shared.error}>{error}</Text>}
        <FlatList
          data={saved}
          keyExtractor={(c) => String(c.id)}
          contentContainerStyle={styles.list}
          ListEmptyComponent={
            <View style={styles.empty}>
              <Text style={styles.emptyTitle}>Nothing saved yet</Text>
              <Text style={styles.muted}>Tap Save on any card in a trail and it will show up here.</Text>
              <Link href="/" asChild>
                <Pressable accessibilityRole="button" style={StyleSheet.flatten([shared.pill, styles.emptyButton])}>
                  <Text style={shared.pillText}>Start a trail</Text>
                </Pressable>
              </Link>
            </View>
          }
          renderItem={({ item }) => (
            <View style={styles.row}>
              {item.thumbnailUrl ? (
                <Image source={{ uri: item.thumbnailUrl }} style={styles.thumb} />
              ) : (
                <View style={[styles.thumb, styles.thumbEmpty]} />
              )}
              <View style={styles.body}>
                <Text style={styles.title}>{item.title}</Text>
                {item.summary ? (
                  <Text style={styles.muted} numberOfLines={2}>
                    {item.summary}
                  </Text>
                ) : null}
                <View style={styles.actions}>
                  <Pressable accessibilityRole="button" style={shared.pill} onPress={() => startFrom(item)} disabled={starting !== null}>
                    <Text style={shared.pillText}>{starting === item.id ? 'Starting…' : 'Trail from here'}</Text>
                  </Pressable>
                  <Pressable accessibilityRole="button" style={shared.pill} onPress={() => openWikipedia(item.title)}>
                    <Text style={shared.pillText}>Read</Text>
                  </Pressable>
                  <Pressable accessibilityRole="button"
                    style={styles.remove}
                    onPress={() => toggleSaved(item)}
                    accessibilityLabel={`Remove ${item.title}`}
                  >
                    <Text style={styles.removeText}>Remove</Text>
                  </Pressable>
                </View>
              </View>
            </View>
          )}
        />
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', marginRight: 16 },
  heading: { fontSize: 17, fontWeight: '700', color: '#111827' },
  list: { padding: 16, gap: 12 },
  row: { flexDirection: 'row', gap: 12, backgroundColor: '#fff', borderRadius: 16, padding: 12 },
  thumb: { width: 64, height: 64, borderRadius: 10, backgroundColor: '#f3f4f6' },
  thumbEmpty: { borderWidth: 1, borderColor: '#e5e7eb' },
  body: { flex: 1, gap: 6 },
  title: { fontSize: 17, fontWeight: '700', color: '#111827' },
  muted: { color: '#6b7280', fontSize: 13 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, alignItems: 'center' },
  remove: { paddingVertical: 8, paddingHorizontal: 6 },
  removeText: { color: '#9ca3af', fontWeight: '600' },
  empty: { alignItems: 'center', gap: 8, marginTop: 48 },
  emptyTitle: { fontSize: 18, fontWeight: '700', color: '#111827' },
  emptyButton: { marginTop: 8 },
});
