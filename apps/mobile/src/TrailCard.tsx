import { useEffect, useState } from 'react';
import * as WebBrowser from 'expo-web-browser';
import { Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { Attachment, Bridge, Concept, fetchBridge, track } from './api';
import { MediaCard } from './MediaCard';
import { markKnown, toggleSaved, useStore } from './store';

type Props = {
  concept: Concept;
  from?: Concept;
  bridge?: Bridge;
  media?: Attachment | null;
  width: number;
  trailId: string;
  onKnowIt: () => void;
};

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

export function wikipediaUrl(title: string): string {
  return `https://en.wikipedia.org/wiki/${encodeURIComponent(title.replace(/ /g, '_'))}`;
}

// Opens Wikipedia in an in-app browser on phones (Back returns to the trail) and a new tab on the web.
export function openWikipedia(title: string) {
  WebBrowser.openBrowserAsync(wikipediaUrl(title)).catch(() => {});
}

export function TrailCard({ concept, from, bridge, media, width, trailId, onKnowIt }: Props) {
  const why = useBridge(bridge);
  const { saved, known } = useStore();
  const isSaved = saved.some((c) => c.id === concept.id);
  const isKnown = known.includes(concept.id);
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
        {concept.summary ?? 'No summary for this one yet. Go deeper to read it on Wikipedia.'}
      </Text>
      {media ? <MediaCard item={media} conceptId={concept.id} trailId={trailId} /> : null}
      <View style={styles.actions}>
        <Pressable accessibilityRole="button"
          style={[styles.button, isKnown && styles.buttonOn]}
          accessibilityLabel={isKnown ? 'You know this; next card' : 'I know this; next card'}
          onPress={() => {
            markKnown(concept.id);
            track('know_it', concept.id, trailId);
            onKnowIt();
          }}
        >
          <Text style={[styles.buttonText, isKnown && styles.buttonTextOn]}>{isKnown ? 'Known ✓' : 'Know it'}</Text>
        </Pressable>
        <Pressable accessibilityRole="button"
          style={styles.button}
          onPress={() => {
            track('go_deeper', concept.id, trailId);
            openWikipedia(concept.title);
          }}
        >
          <Text style={styles.buttonText}>Go deeper</Text>
        </Pressable>
        <Pressable accessibilityRole="button"
          style={[styles.button, isSaved && styles.buttonOn]}
          onPress={() => {
            if (toggleSaved(concept)) track('save', concept.id, trailId);
          }}
        >
          <Text style={[styles.buttonText, isSaved && styles.buttonTextOn]}>{isSaved ? 'Saved ✓' : 'Save'}</Text>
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
  buttonOn: { backgroundColor: '#4f46e5' },
  buttonTextOn: { color: '#fff' },
  attribution: { fontSize: 11, color: '#9ca3af' },
});
