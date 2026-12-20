import * as WebBrowser from 'expo-web-browser';
import { Image, Pressable, StyleSheet, Text, View } from 'react-native';

import { Attachment, track } from './api';

const LABEL: Record<Attachment['kind'], string> = { video: 'Video', paper: 'Paper', object: 'Museum object' };
const ACTION: Record<Attachment['kind'], string> = {
  video: 'Watch on YouTube',
  paper: 'Read the paper',
  object: 'See it at the museum',
};

// Who to credit, as each source asks: the channel for YouTube, the museum and its licence for objects,
// the authors and journal for papers.
function credit(item: Attachment): string {
  if (item.source === 'youtube') return `${item.attribution ?? 'YouTube'} · YouTube`;
  if (item.kind === 'object') return [item.attribution, item.license].filter(Boolean).join(' · ');
  return item.attribution ?? '';
}

// YouTube's "maxres" thumbnail is missing for many videos (it serves a grey placeholder instead);
// "hq" exists for all of them and is plenty for a small card.
function imageUrl(item: Attachment): string | null {
  return item.source === 'youtube' ? (item.mediaUrl?.replace('/maxresdefault.', '/hqdefault.') ?? null) : item.mediaUrl;
}

type Props = { item: Attachment; conceptId: number; trailId: string };

// The trail step's video, paper or museum object. Tapping opens the item's own page (in an in-app
// browser on phones), so nothing from YouTube is played or kept here.
export function MediaCard({ item, conceptId, trailId }: Props) {
  const open = () => {
    track('go_deeper', conceptId, trailId, { media: item.kind, contentId: item.contentId });
    WebBrowser.openBrowserAsync(item.url).catch(() => {});
  };
  return (
    <Pressable
      accessibilityRole="link"
      accessibilityLabel={`${LABEL[item.kind]}: ${item.title}. ${ACTION[item.kind]}`}
      onPress={open}
      style={({ pressed }) => [styles.box, pressed && styles.pressed]}
    >
      {item.mediaUrl ? (
        <View>
          <Image source={{ uri: imageUrl(item) ?? undefined }} style={styles.thumb} resizeMode="cover" />
          {item.kind === 'video' ? (
            <View style={styles.play}>
              <Text style={styles.playText}>▶</Text>
            </View>
          ) : null}
        </View>
      ) : null}
      <View style={styles.body}>
        <Text style={styles.kind}>{LABEL[item.kind]}</Text>
        <Text style={styles.title} numberOfLines={2}>
          {item.title}
        </Text>
        {credit(item) ? (
          <Text style={styles.credit} numberOfLines={1}>
            {credit(item)}
          </Text>
        ) : null}
        <Text style={styles.action}>{ACTION[item.kind]} ›</Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  box: {
    flexDirection: 'row',
    gap: 12,
    padding: 10,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#e5e7eb',
    backgroundColor: '#fafafa',
  },
  pressed: { backgroundColor: '#eef2ff' },
  thumb: { width: 112, height: 84, borderRadius: 10, backgroundColor: '#f3f4f6' },
  play: {
    position: 'absolute',
    top: 26,
    left: 40,
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: 'rgba(0,0,0,0.6)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  playText: { color: '#fff', fontSize: 13, marginLeft: 2 },
  body: { flex: 1, gap: 2 },
  kind: { fontSize: 11, fontWeight: '700', color: '#6366f1', textTransform: 'uppercase', letterSpacing: 0.5 },
  title: { fontSize: 14, fontWeight: '600', color: '#111827' },
  credit: { fontSize: 12, color: '#6b7280' },
  action: { fontSize: 12, fontWeight: '600', color: '#3730a3', marginTop: 2 },
});
