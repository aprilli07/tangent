import { Image, Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import { Concept, track } from './api';

type Props = { concept: Concept; from?: Concept; width: number };

export function TrailCard({ concept, from, width }: Props) {
  const url = `https://en.wikipedia.org/wiki/${encodeURIComponent(concept.title.replace(/ /g, '_'))}`;
  return (
    <View style={[styles.card, { width: width - 32 }]}>
      {from && <Text style={styles.from}>from {from.title}</Text>}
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
      <Text style={styles.attribution}>Source: Wikipedia (CC BY-SA 4.0)</Text>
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
