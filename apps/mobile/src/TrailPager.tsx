import { useCallback, useEffect, useRef, useState } from 'react';
import { FlatList, ListViewToken, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Concept, track, Trail } from './api';
import { shared } from './layout';
import { TrailCard } from './TrailCard';

// Swipe on touch screens, Back/Next buttons everywhere, arrow keys on the web.
export function TrailPager({ trail, width }: { trail: Trail; width: number }) {
  const [index, setIndex] = useState(0);
  // Pages of a horizontal list don't stretch to its height, so each one is given it explicitly.
  const [height, setHeight] = useState<number | undefined>(undefined);
  const listRef = useRef<FlatList>(null);
  const count = trail.steps.length;

  // FlatList requires a stable callback; changing it between renders throws.
  const onViewable = useCallback(({ viewableItems }: { viewableItems: ListViewToken[] }) => {
    const first = viewableItems[0];
    if (!first) return;
    setIndex(first.index ?? 0);
    track('card_view', (first.item as Concept).id);
  }, []);

  function goTo(next: number) {
    if (next < 0 || next >= count) return;
    listRef.current?.scrollToIndex({ index: next, animated: true });
    setIndex(next);
  }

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

  return (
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
        style={styles.list}
        onLayout={(e) => setHeight(e.nativeEvent.layout.height)}
        renderItem={({ item, index: i }) => (
          // A card taller than the screen (small phones, landscape) scrolls; Back/Next stay put.
          <ScrollView style={{ width, height }} contentContainerStyle={styles.page}>
            <TrailCard
              concept={item}
              from={trail.steps[i - 1]}
              bridge={i > 0 ? trail.bridges?.[i - 1] : undefined}
              width={width}
            />
          </ScrollView>
        )}
      />
      <View style={styles.nav}>
        <Pressable
          style={[shared.pill, index === 0 && styles.disabled]}
          onPress={() => goTo(index - 1)}
          disabled={index === 0}
        >
          <Text style={shared.pillText}>← Back</Text>
        </Pressable>
        <Text style={styles.progress}>
          {index + 1} / {count}
        </Text>
        <Pressable
          style={[shared.pill, index >= count - 1 && styles.disabled]}
          onPress={() => goTo(index + 1)}
          disabled={index >= count - 1}
        >
          <Text style={shared.pillText}>Next →</Text>
        </Pressable>
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  list: { flex: 1 },
  page: { paddingTop: 16, paddingBottom: 8 },
  nav: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginHorizontal: 16,
    marginVertical: 12,
  },
  disabled: { opacity: 0.4 },
  progress: { color: '#6b7280' },
});
