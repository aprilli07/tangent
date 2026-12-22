import * as Linking from 'expo-linking';
import { router } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  ListViewToken,
  Platform,
  Pressable,
  ScrollView,
  ScrollViewInstance,
  Share,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import { ApiError, generateTrail, track, Trail } from './api';
import { shared } from './layout';
import { TrailCard } from './TrailCard';

// Leaving a card sooner than this counts as skipping it: too fast to read even a short summary.
const SKIP_MS = 1500;

type Page = { kind: 'card'; at: number } | { kind: 'end' };

// Swipe on touch screens, Back/Next buttons everywhere, arrow keys on the web. After the last card
// comes an end page: where you went, keep going from the last topic, or share the trail.
export function TrailPager({ trail, width }: { trail: Trail; width: number }) {
  const count = trail.steps.length;
  const pages: Page[] = [...trail.steps.map((_, at) => ({ kind: 'card' as const, at })), { kind: 'end' }];
  const [index, setIndex] = useState(0);
  // The page being shown or scrolled to, updated at once: quick key presses or taps happen before a
  // re-render, and each must step from the previous one, not from the last rendered index.
  const at = useRef(0);
  // Set while a Back/Next/arrow scroll animates, so the pages it passes don't count as viewed.
  const target = useRef<number | null>(null);
  // The card on screen and since when, and the ones that stayed long enough to read.
  const showing = useRef<{ id: number; since: number } | null>(null);
  const read = useRef(new Set<number>());
  // Pages of a horizontal list don't stretch to its height, so each one is given it explicitly.
  const [height, setHeight] = useState<number | undefined>(undefined);
  const listRef = useRef<FlatList<Page>>(null);
  const crumbsRef = useRef<ScrollViewInstance>(null);

  // FlatList requires a stable callback; changing it between renders throws.
  const onViewable = useCallback(
    ({ viewableItems }: { viewableItems: ListViewToken[] }) => {
      const first = viewableItems[0];
      const page = first?.item as Page | undefined;
      if (!page) return;
      const shown = first.index ?? 0;
      if (target.current !== null && shown !== target.current) return;
      target.current = null;
      at.current = shown;
      setIndex(shown);
      const id = page.kind === 'card' ? trail.steps[page.at].id : null;
      const left = showing.current;
      if (left && left.id !== id) {
        if (Date.now() - left.since >= SKIP_MS) read.current.add(left.id);
        else if (!read.current.has(left.id)) track('skip', left.id, trail.id); // not when flicking back past it
      }
      if (left?.id !== id) showing.current = id === null ? null : { id, since: Date.now() };
      if (id !== null) track('card_view', id, trail.id);
      else track('trail_complete', undefined, trail.id, { steps: trail.steps.length });
    },
    // the pager is keyed by trail id, so these never change for its lifetime
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  function goTo(next: number) {
    if (next < 0 || next >= pages.length) return;
    at.current = next;
    target.current = next;
    listRef.current?.scrollToIndex({ index: next, animated: true });
    setIndex(next);
  }

  const step = (by: number) => goTo(at.current + by);

  useEffect(() => {
    if (Platform.OS !== 'web') return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement | null)?.tagName === 'INPUT') return;
      if (e.key === 'ArrowRight') step(1);
      if (e.key === 'ArrowLeft') step(-1);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const done = index >= count;
  const seen = trail.steps.slice(0, Math.min(index, count - 1) + 1);

  return (
    <>
      <ScrollView
        ref={crumbsRef}
        horizontal
        showsHorizontalScrollIndicator={false}
        style={styles.crumbs}
        contentContainerStyle={styles.crumbsContent}
        onContentSizeChange={() => crumbsRef.current?.scrollToEnd({ animated: true })}
      >
        {seen.map((c, i) => (
          <View key={c.id} style={styles.crumbRow}>
            {i > 0 && <Text style={styles.arrow}>→</Text>}
            <Pressable accessibilityRole="button" onPress={() => goTo(i)} accessibilityLabel={`Go back to ${c.title}`}>
              <Text style={[styles.crumb, i === index && styles.crumbHere]} numberOfLines={1}>
                {c.title}
              </Text>
            </Pressable>
          </View>
        ))}
      </ScrollView>
      <View style={styles.progress} accessibilityLabel={`Card ${Math.min(index + 1, count)} of ${count}`}>
        {trail.steps.map((c, i) => (
          <View key={c.id} style={[styles.segment, (i <= index || done) && styles.segmentOn]} />
        ))}
      </View>

      <FlatList
        ref={listRef}
        data={pages}
        keyExtractor={(p) => (p.kind === 'card' ? String(trail.steps[p.at].id) : 'end')}
        horizontal
        pagingEnabled
        showsHorizontalScrollIndicator={false}
        onViewableItemsChanged={onViewable}
        getItemLayout={(_, i) => ({ length: width, offset: width * i, index: i })}
        style={styles.list}
        onLayout={(e) => setHeight(e.nativeEvent.layout.height)}
        renderItem={({ item }) => (
          // A card taller than the screen (small phones, landscape) scrolls; Back/Next stay put.
          <ScrollView style={{ width, height }} contentContainerStyle={styles.page}>
            {item.kind === 'card' ? (
              <TrailCard
                concept={trail.steps[item.at]}
                from={trail.steps[item.at - 1]}
                bridge={item.at > 0 ? trail.bridges?.[item.at - 1] : undefined}
                media={trail.media?.[item.at]}
                width={width}
                trailId={trail.id}
                onKnowIt={() => goTo(item.at + 1)}
              />
            ) : (
              <EndCard trail={trail} width={width} />
            )}
          </ScrollView>
        )}
      />
      <View style={styles.nav}>
        <Pressable accessibilityRole="button"
          style={StyleSheet.flatten([shared.pill, index === 0 && styles.disabled])}
          onPress={() => step(-1)}
          disabled={index === 0}
        >
          <Text style={shared.pillText}>← Back</Text>
        </Pressable>
        <Text style={styles.count}>{done ? 'Done' : `${index + 1} / ${count}`}</Text>
        <Pressable accessibilityRole="button"
          style={StyleSheet.flatten([shared.pill, done && styles.disabled])}
          onPress={() => step(1)}
          disabled={done}
        >
          <Text style={shared.pillText}>{index === count - 1 ? 'Finish →' : 'Next →'}</Text>
        </Pressable>
      </View>
    </>
  );
}

function EndCard({ trail, width }: { trail: Trail; width: number }) {
  const first = trail.steps[0];
  const last = trail.steps[trail.steps.length - 1];
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function keepGoing() {
    setBusy(true);
    setNote(null);
    try {
      const next = await generateTrail(last.title);
      track('branch', last.id, trail.id, { next_trail: next.id });
      router.push({ pathname: '/trail/[id]', params: { id: next.id } });
    } catch (e) {
      setNote(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function share() {
    const url = Platform.OS === 'web' ? window.location.href : Linking.createURL(`/trail/${trail.id}`);
    const message = `From ${first.title} to ${last.title} in ${trail.steps.length} steps on Tangent: ${url}`;
    track('share', undefined, trail.id);
    try {
      if (Platform.OS === 'web') {
        await navigator.clipboard.writeText(url);
        setNote('Link copied.');
      } else {
        await Share.share({ message });
      }
    } catch {
      setNote(url);
    }
  }

  return (
    <View style={[styles.end, { width: width - 32 }]}>
      <Text style={styles.endTitle}>Trail complete</Text>
      <Text style={styles.endPath}>
        {trail.steps.map((c) => c.title).join('  →  ')}
      </Text>
      <Text style={styles.endText}>
        From {first.title} to {last.title} in {trail.steps.length} steps.
      </Text>
      <View style={styles.endActions}>
        <Pressable accessibilityRole="button" style={styles.primary} onPress={keepGoing} disabled={busy}>
          {busy ? (
            <ActivityIndicator color="#fff" />
          ) : (
            <Text style={styles.primaryText}>Keep going from {last.title}</Text>
          )}
        </Pressable>
        <Pressable accessibilityRole="button" style={shared.pill} onPress={share}>
          <Text style={shared.pillText}>{Platform.OS === 'web' ? 'Copy link' : 'Share'}</Text>
        </Pressable>
        <Pressable accessibilityRole="button" style={shared.pill} onPress={() => router.navigate('/')}>
          <Text style={shared.pillText}>New topic</Text>
        </Pressable>
      </View>
      {note && <Text style={styles.note}>{note}</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  crumbs: { flexGrow: 0, marginTop: 8 },
  crumbsContent: { paddingHorizontal: 16, alignItems: 'center' },
  crumbRow: { flexDirection: 'row', alignItems: 'center' },
  arrow: { color: '#9ca3af', marginHorizontal: 6 },
  crumb: { color: '#6b7280', fontSize: 13, maxWidth: 160 },
  crumbHere: { color: '#3730a3', fontWeight: '700' },
  progress: { flexDirection: 'row', gap: 4, marginHorizontal: 16, marginTop: 10 },
  segment: { flex: 1, height: 4, borderRadius: 2, backgroundColor: '#e5e7eb' },
  segmentOn: { backgroundColor: '#6366f1' },
  list: { flex: 1 },
  page: { paddingTop: 12, paddingBottom: 8 },
  nav: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginHorizontal: 16,
    marginVertical: 12,
  },
  disabled: { opacity: 0.4 },
  count: { color: '#6b7280' },
  end: {
    marginHorizontal: 16,
    padding: 24,
    borderRadius: 20,
    backgroundColor: '#fff',
    gap: 14,
    shadowColor: '#000',
    shadowOpacity: 0.08,
    shadowRadius: 12,
    elevation: 3,
  },
  endTitle: { fontSize: 26, fontWeight: '800', color: '#111827' },
  endPath: { fontSize: 15, lineHeight: 24, color: '#3730a3' },
  endText: { color: '#6b7280' },
  endActions: { gap: 10, alignItems: 'flex-start' },
  primary: {
    backgroundColor: '#4f46e5',
    borderRadius: 12,
    paddingVertical: 12,
    paddingHorizontal: 18,
    minHeight: 44,
    justifyContent: 'center',
  },
  primaryText: { color: '#fff', fontWeight: '700' },
  note: { color: '#6b7280' },
});
