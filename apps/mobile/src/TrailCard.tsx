import { useEffect, useState } from 'react';
import { Image, Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import { Bridge, Concept, fetchBridge, track } from './api';

type Props = { concept: Concept; from?: Concept; bridge?: Bridge; width: number };

// The trail response carries cached bridges; a pending one is fetched when its card mounts.
function useBridge(initial?: Bridge): { text: string | null; loading: boolean } {
  const key = initial ? `${initial.srcId}>${initial.dstId}` : '';
  const [fetched, setFetched] = useState<{ key: string; bridge: Bridge | null } | null>(null);
  useEffect(() => {
    if (initial?.status !== 'pending') return;
    let live = true;
    fetchBridge(initial.srcId, initial.dstId).then((bridge) => {
      if (live) setFetched({ key, bridge });
    });
    return () => {
      live = false;
    };
  }, [initial, key]);

  const bridge = initial?.status === 'pending' ? (fetched?.key === key ? fetched.bridge : undefined) : initial;
  if (bridge === undefined && initial?.status === 'pending') return { text: null, loading: true };
  return { text: bridge?.status === 'ready' ? bridge.text : null, loading: false };
}

export function TrailCard({ concept, from, bridge, width }: Props) {
  const url = `https://en.wikipedia.org/wiki/${encodeURIComponent(concept.title.replace(/ /g, '_'))}`;
  const why = useBridge(bridge);
  return (
    <View style={[styles.card, { width: width - 32 }]}>
      {from && <Text style={styles.from}>from {from.title}</Text>}
      {from && (why.text || why.loading) ? (
        <View style={styles.bridge}>
          <Text style={[styles.bridgeText, why.loading && styles.bridgeLoading]}>
            {why.text ?? 'Finding the connection…'}
          </Text>
        </View>
      ) : null}
      <Text style={styles.title}>{concept.title}</Text>
      {concept.thumbnailUrl ? (
        <Image source={{ uri: concept.thumbnailUrl }} style={styles.image} resizeMode="cover" />
      ) : null}
      <Text style={styles.summary} numberOfLines={8}>
        {concept.summary ??
          'Summary not fetched yet. Run the Wikipedia connector for this concept.'}
      </Text>
      <View style={styles.actions}>
        <Pressable style={styles.button} onPress={() => track('know_it', concept.id)}>
          <Text style={styles.buttonText}>Know it</Text>
        </Pressable>
        <Pressable
          style={styles.button}
          onPress={() => {
            track('go_deeper', concept.id);
            Linking.openURL(url);
          }}
        >
          <Text style={styles.buttonText}>Go deeper</Text>
        </Pressable>
        <Pressable style={styles.button} onPress={() => track('save', concept.id)}>
          <Text style={styles.buttonText}>Save</Text>
        </Pressable>
      </View>
      <Text style={styles.attribution}>
        Source: Wikipedia (CC BY-SA 4.0){why.text ? '. Connection written by AI from both summaries.' : ''}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    marginHorizontal: 16,
    padding: 20,
    borderRadius: 20,
    backgroundColor: '#fff',
    shadowColor: '#000',
    shadowOpacity: 0.08,
    shadowRadius: 12,
    elevation: 3,
    gap: 12,
  },
  from: { fontSize: 13, color: '#6b7280' },
  bridge: { borderLeftWidth: 3, borderLeftColor: '#a5b4fc', paddingLeft: 10 },
  bridgeText: { fontSize: 15, lineHeight: 21, color: '#3730a3', fontStyle: 'italic' },
  bridgeLoading: { color: '#9ca3af' },
  title: { fontSize: 26, fontWeight: '700', color: '#111827' },
  image: { width: '100%', height: 180, borderRadius: 12, backgroundColor: '#f3f4f6' },
  summary: { fontSize: 16, lineHeight: 23, color: '#374151' },
  actions: { flexDirection: 'row', gap: 8 },
  button: {
    paddingVertical: 8,
    paddingHorizontal: 14,
    borderRadius: 999,
    backgroundColor: '#eef2ff',
  },
  buttonText: { color: '#3730a3', fontWeight: '600' },
  attribution: { fontSize: 11, color: '#9ca3af' },
});
